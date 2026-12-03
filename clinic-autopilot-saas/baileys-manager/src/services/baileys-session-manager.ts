import { PrismaClient } from '@prisma/client';
import { WASocket, makeWASocket, useMultiFileAuthState, DisconnectReason, fetchLatestBaileysVersion } from '@whiskeysockets/baileys';
import pino from 'pino';
import { prisma } from '../lib/prisma';

const logger = pino({ level: process.env.LOG_LEVEL || 'info' });

export interface ClinicSessionConfig {
  clinicId: string;
  sessionId: string;
  authDir: string;
  clinicName: string;
}

export interface SessionInstance {
  socket: WASocket;
  config: ClinicSessionConfig;
  qrCode?: string;
  qrExpiresAt?: Date;
  status: 'CONNECTING' | 'CONNECTED' | 'DISCONNECTED' | 'FAILED' | 'QR_PENDING';
  lastActivity: Date;
  messageHandler: (message: any) => Promise<void>;
}

class BaileysSessionManager {
  private sessions: Map<string, SessionInstance> = new Map();
  private prisma: PrismaClient;
  private messageHandler: (clinicId: string, message: any) => Promise<void>;

  constructor(messageHandler: (clinicId: string, message: any) => Promise<void>) {
    this.prisma = prisma;
    this.messageHandler = messageHandler;
  }

  /**
   * Start a Baileys session for a clinic
   */
  async startSession(config: ClinicSessionConfig): Promise<void> {
    const { clinicId, sessionId, authDir, clinicName } = config;
    
    logger.info({ clinicId, sessionId }, 'Starting Baileys session');

    // Update status to CONNECTING
    await this.updateSessionStatus(clinicId, 'CONNECTING');

    try {
      // Load auth state
      const { state, saveCreds } = await useMultiFileAuthState(authDir);

      // Get latest Baileys version
      const { version, isLatest } = await fetchLatestBaileysVersion();
      logger.info({ version, isLatest }, 'Baileys version');

      // Create socket
      const socket = makeWASocket({
        auth: state,
        version,
        logger: pino({ level: 'silent' }),
        printQRInTerminal: false,
        browser: ['Clinic Autopilot', 'Chrome', '1.0'],
      });

      // Store session instance
      const session: SessionInstance = {
        socket,
        config,
        status: 'CONNECTING',
        lastActivity: new Date(),
        messageHandler: async (message) => {
          await this.messageHandler(clinicId, message);
        },
      };

      this.sessions.set(clinicId, session);

      // Set up event handlers
      this.setupEventHandlers(socket, clinicId, saveCreds);

      // Update status in database
      await this.updateSessionStatus(clinicId, 'CONNECTING');

    } catch (error) {
      logger.error({ err: error, clinicId }, 'Failed to start Baileys session');
      await this.updateSessionStatus(clinicId, 'FAILED', { error: error instanceof Error ? error.message : 'Unknown error' });
      throw error;
    }
  }

  /**
   * Stop a Baileys session
   */
  async stopSession(clinicId: string): Promise<void> {
    const session = this.sessions.get(clinicId);
    if (!session) {
      logger.warn({ clinicId }, 'Session not found for stop');
      return;
    }

    logger.info({ clinicId }, 'Stopping Baileys session');

    try {
      await session.socket.logout();
    } catch (error) {
      logger.error({ err: error, clinicId }, 'Error during logout');
    }

    this.sessions.delete(clinicId);
    await this.updateSessionStatus(clinicId, 'DISCONNECTED');
  }

  /**
   * Restart a Baileys session
   */
  async restartSession(clinicId: string): Promise<void> {
    const session = this.sessions.get(clinicId);
    if (session) {
      await this.stopSession(clinicId);
    }

    // Re-fetch config from database
    const clinicSession = await this.prisma.baileysSession.findUnique({ where: { clinicId } });
    if (clinicSession) {
      await this.startSession({
        clinicId,
        sessionId: clinicSession.sessionId,
        authDir: (clinicSession.authData as any)?.authDir || `/app/data/sessions/${clinicSession.sessionId}`,
        clinicName: clinicSession.businessName || 'Clinic',
      });
    }
  }

  /**
   * Get session status
   */
  getSessionStatus(clinicId: string): SessionInstance['status'] | null {
    return this.sessions.get(clinicId)?.status || null;
  }

  /**
   * Get all active sessions
   */
  getActiveSessions(): string[] {
    return Array.from(this.sessions.keys());
  }

  /**
   * Send a message from a clinic's session
   */
  async sendMessage(clinicId: string, to: string, text: string): Promise<boolean> {
    const session = this.sessions.get(clinicId);
    if (!session || session.status !== 'CONNECTED') {
      logger.warn({ clinicId, status: session?.status }, 'Cannot send message - session not connected');
      return false;
    }

    try {
      await session.socket.sendMessage(to, { text });
      return true;
    } catch (error) {
      logger.error({ err: error, clinicId, to }, 'Failed to send message');
      return false;
    }
  }

  /**
   * Set up socket event handlers
   */
  private setupEventHandlers(
    socket: WASocket,
    clinicId: string,
    saveCreds: () => Promise<void>
  ): void {
    // Connection update
    socket.ev.on('connection.update', async (update) => {
      const { connection, lastDisconnect, qr } = update;

      if (qr) {
        logger.info({ clinicId }, 'QR code received');
        const qrCode = qr as string;
        const qrExpiresAt = new Date(Date.now() + 5 * 60 * 1000); // 5 minutes
        
        this.sessions.get(clinicId)!.qrCode = qrCode;
        this.sessions.get(clinicId)!.qrExpiresAt = qrExpiresAt;
        
        await this.updateSessionStatus(clinicId, 'QR_PENDING', { qrCode, qrExpiresAt });
      }

      if (connection === 'open') {
        logger.info({ clinicId }, 'Baileys connected');
        this.sessions.get(clinicId)!.status = 'CONNECTED';
        this.sessions.get(clinicId)!.lastActivity = new Date();
        
        await this.updateSessionStatus(clinicId, 'CONNECTED', {
          phoneNumber: socket.user?.id?.split(':')[0],
          businessName: socket.user?.name,
        });
      }

      if (connection === 'close') {
        const statusCode = (lastDisconnect?.error as any)?.output?.statusCode;
        const shouldReconnect = statusCode !== DisconnectReason.loggedOut;
        
        logger.info({ clinicId, statusCode, shouldReconnect }, 'Baileys connection closed');
        
        this.sessions.get(clinicId)!.status = 'DISCONNECTED';
        await this.updateSessionStatus(clinicId, 'DISCONNECTED');

        if (shouldReconnect) {
          logger.info({ clinicId }, 'Reconnecting in 10 seconds...');
          setTimeout(() => this.restartSession(clinicId), 10000);
        } else {
          logger.warn({ clinicId }, 'Logged out - not reconnecting automatically');
        }
      }
    });

    // Credentials updated
    socket.ev.on('creds.update', saveCreds);

    // Messages received
    socket.ev.on('messages.upsert', async ({ messages, type }) => {
      if (type !== 'notify') return;

      for (const message of messages) {
        if (!message.message || message.key.fromMe) continue;

        const session = this.sessions.get(clinicId);
        if (session) {
          session.lastActivity = new Date();
        }

        try {
          await this.messageHandler(clinicId, message);
        } catch (error) {
          logger.error({ err: error, clinicId }, 'Error handling message');
        }
      }
    });

    // Presence updates
    socket.ev.on('presence.update', ({ id, presences }) => {
      // Handle presence if needed
    });

    // Chats update
    socket.ev.on('chats.upsert', () => {
      // Handle chat list updates if needed
    });
  }

  /**
   * Update session status in database
   */
  private async updateSessionStatus(
    clinicId: string,
    status: SessionInstance['status'],
    data?: { qrCode?: string; qrExpiresAt?: Date; phoneNumber?: string; businessName?: string; error?: string }
  ): Promise<void> {
    try {
      const updateData: any = {
        status,
        lastSeenAt: new Date(),
      };

      if (data?.qrCode) {
        updateData.qrCode = data.qrCode;
        updateData.qrExpiresAt = data.qrExpiresAt;
      }
      if (data?.phoneNumber) updateData.phoneNumber = data.phoneNumber;
      if (data?.businessName) updateData.businessName = data.businessName;
      if (status === 'CONNECTED') updateData.connectedAt = new Date();

      await this.prisma.baileysSession.update({
        where: { clinicId },
        data: updateData,
      });

      // If connected, update clinic settings with WhatsApp number
      if (status === 'CONNECTED' && data?.phoneNumber) {
        await this.prisma.clinicSettings.upsert({
          where: { clinicId },
          create: { clinicId, whatsappNumber: data.phoneNumber },
          update: { whatsappNumber: data.phoneNumber },
        });
      }
    } catch (error) {
      logger.error({ err: error, clinicId }, 'Failed to update session status in database');
    }
  }

  /**
   * Health check - restart stale sessions
   */
  async healthCheck(): Promise<void> {
    const now = new Date();
    const staleThreshold = 5 * 60 * 1000; // 5 minutes

    for (const [clinicId, session] of this.sessions.entries()) {
      const timeSinceActivity = now.getTime() - session.lastActivity.getTime();
      
      if (timeSinceActivity > staleThreshold && session.status === 'CONNECTED') {
        logger.warn({ clinicId, timeSinceActivity }, 'Session appears stale, restarting');
        await this.restartSession(clinicId);
      }
    }
  }

  /**
   * Initialize all sessions from database on startup
   */
  async initializeAllSessions(): Promise<void> {
    logger.info('Initializing all Baileys sessions from database');

    const sessions = await this.prisma.baileysSession.findMany({
      where: {
        status: { in: ['QR_PENDING', 'CONNECTING', 'CONNECTED', 'DISCONNECTED'] },
      },
    });

    for (const session of sessions) {
      try {
        await this.startSession({
          clinicId: session.clinicId,
          sessionId: session.sessionId,
          authDir: (session.authData as any)?.authDir || `/app/data/sessions/${session.sessionId}`,
          clinicName: session.businessName || 'Clinic',
        });
      } catch (error) {
        logger.error({ err: error, clinicId: session.clinicId }, 'Failed to initialize session');
      }
    }

    logger.info({ count: sessions.length }, 'Session initialization complete');
  }
}

export const baileysSessionManager = new BaileysSessionManager(async (clinicId, message) => {
  // This will be overridden by the main index.ts with the actual message handler
  logger.debug({ clinicId }, 'Message received (no handler registered)');
});