"""
Self-hosted WebRTC Voice Channel - Free Exotel Alternative

Uses aiortc for WebRTC handling, Sarvam AI for TTS, and integrates
with the existing assistant engine for intelligent conversations.

Architecture:
- WebRTC signaling via WebSocket
- Media processing via aiortc
- Sarvam TTS for speech synthesis
- Assistant engine for intent handling
- Works in browser/mobile app (no PSTN needed)
"""
import asyncio
import json
import logging
import uuid
from typing import Dict, Optional, Any, Set
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from aiortc import RTCPeerConnection, RTCSessionDescription, MediaStreamTrack
from aiortc.contrib.media import MediaPlayer, MediaRecorder
import aiohttp
from aiohttp import web

from app.core.middleware import get_current_clinic, require_clinic_id
from app.channels.voice import text_to_speech_sarvam
from app.assistant.engine import handle_incoming

logger = logging.getLogger(__name__)


class CallState(Enum):
    NEW = "new"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    SPEAKING = "speaking"
    LISTENING = "listening"
    ENDED = "ended"


@dataclass
class VoiceSession:
    """Represents an active WebRTC voice session."""
    session_id: str
    clinic_id: str
    caller_phone: str  # WebRTC client identifier
    pc: RTCPeerConnection
    state: CallState = CallState.NEW
    created_at: datetime = field(default_factory=datetime.now)
    last_activity: datetime = field(default_factory=datetime.now)
    audio_track: Optional[MediaStreamTrack] = None
    conversation_context: Dict = field(default_factory=dict)


class SarvamTTSPlayer(MediaStreamTrack):
    """
    Custom MediaStreamTrack that generates audio from Sarvam TTS on-the-fly.
    """
    kind = "audio"

    def __init__(self, clinic_id: str, text: str, language: str = "en-IN", speaker: str = "kavya"):
        super().__init__()
        self.clinic_id = clinic_id
        self.text = text
        self.language = language
        self.speaker = speaker
        self._audio_data: Optional[bytes] = None
        self._position = 0
        self._sample_rate = 8000  # Standard telephony sample rate
        self._channels = 1
        self._sample_width = 2  # 16-bit

    async def _generate_audio(self):
        """Generate TTS audio from Sarvam."""
        audio_bytes = await text_to_speech_sarvam(
            self.text,
            language_code=self.language,
            speaker=self.speaker
        )
        if audio_bytes:
            self._audio_data = audio_bytes
        else:
            # Fallback: generate silence
            self._audio_data = b'\x00' * 1600  # 100ms of silence at 8kHz

    async def recv(self):
        """Generate audio frames for WebRTC."""
        from aiortc import AudioFrame
        import av

        if self._audio_data is None:
            await self._generate_audio()

        # Create audio frame (20ms frames at 8kHz = 160 samples)
        frame_size = 160
        if self._position >= len(self._audio_data):
            # End of audio - return silence frame
            data = b'\x00' * (frame_size * self._sample_width * self._channels)
            self._position = 0
        else:
            end = min(self._position + frame_size * self._sample_width, len(self._audio_data))
            data = self._audio_data[self._position:end]
            self._position = end
            if len(data) < frame_size * self._sample_width:
                # Pad with silence
                data += b'\x00' * (frame_size * self._sample_width - len(data))

        frame = AudioFrame.from_ndarray(
            data,
            format="s16",
            layout="mono",
            sample_rate=self._sample_rate
        )
        frame.pts = self._position
        frame.time_base = av.time_base
        return frame


class WebRTCVoiceHandler:
    """
    Main handler for WebRTC voice calls.
    Manages sessions, signaling, and media processing.
    """
    
    def __init__(self):
        self.sessions: Dict[str, VoiceSession] = {}
        self.pending_ice: Dict[str, list] = {}
        
    async def create_session(self, clinic_id: str, caller_id: str) -> VoiceSession:
        """Create a new voice session."""
        session_id = str(uuid.uuid4())[:8]
        
        pc = RTCPeerConnection()
        session = VoiceSession(
            session_id=session_id,
            clinic_id=clinic_id,
            caller_phone=caller_id,
            pc=pc,
            state=CallState.CONNECTING
        )
        
        self.sessions[session_id] = session
        
        # Set up event handlers
        @pc.on("track")
        def on_track(track):
            logger.info(f"Received track: {track.kind}")
            if track.kind == "audio":
                session.audio_track = track
                asyncio.create_task(self._handle_audio_track(session, track))
        
        @pc.on("iceconnectionstatechange")
        async def on_ice_state_change():
            logger.info(f"ICE state: {pc.iceConnectionState}")
            if pc.iceConnectionState == "connected":
                session.state = CallState.CONNECTED
                # Send greeting
                await self.send_greeting(session)
            elif pc.iceConnectionState in ("failed", "closed", "disconnected"):
                await self.end_session(session_id)
        
        @pc.on("datachannel")
        def on_datachannel(channel):
            logger.info(f"Data channel: {channel.label}")
            channel.on("message", lambda msg: asyncio.create_task(
                self._handle_datachannel_message(session, channel, msg)
            ))
        
        return session
    
    async def _handle_audio_track(self, session: VoiceSession, track: MediaStreamTrack):
        """Process incoming audio from caller."""
        try:
            while True:
                frame = await track.recv()
                session.last_activity = datetime.now()
                
                # Convert frame to bytes for STT (Speech-to-Text)
                # For now, we'll use a simple approach - in production, integrate with STT service
                # This is where you'd send audio to a speech recognition service
                
                # For demo, we'll simulate STT by detecting voice activity
                # In production, integrate with Google Speech-to-Text, Azure, or open-source Whisper
                
        except Exception as e:
            logger.error(f"Audio track error: {e}")
    
    async def _handle_datachannel_message(self, session: VoiceSession, channel, message: str):
        """Handle text messages from data channel (for STT results, commands)."""
        try:
            data = json.loads(message)
            msg_type = data.get("type")
            
            if msg_type == "transcript":
                # Received speech-to-text result from client
                transcript = data.get("text", "")
                await self.process_caller_text(session, transcript)
            elif msg_type == "command":
                # Handle commands like mute, hold, etc.
                pass
        except json.JSONDecodeError:
            logger.warning(f"Invalid data channel message: {message}")
    
    async def process_caller_text(self, session: VoiceSession, text: str):
        """Process caller's speech (converted to text) through assistant engine."""
        session.state = CallState.SPEAKING
        session.last_activity = datetime.now()
        
        # Process through assistant engine
        replies = await handle_incoming(
            session.caller_phone,
            text,
            session.clinic_id
        )
        
        # Send each reply as TTS
        for reply in replies:
            await self.send_tts(session, reply)
        
        session.state = CallState.LISTENING
    
    async def send_greeting(self, session: VoiceSession):
        """Send initial greeting to caller."""
        config = get_current_clinic()
        greeting = (
            f"Hello! Welcome to {config.name}. "
            f"How can I help you today? You can book an appointment, "
            f"check your schedule, or speak to our staff."
        )
        await self.send_tts(session, greeting)
    
    async def send_tts(self, session: VoiceSession, text: str):
        """Send TTS audio to caller via WebRTC."""
        config = get_current_clinic()
        
        # Create TTS track
        tts_track = SarvamTTSPlayer(
            clinic_id=session.clinic_id,
            text=text,
            language="en-IN",
            speaker=config.sarvam_speaker
        )
        
        # Add track to peer connection
        sender = session.pc.addTrack(tts_track)
        
        # Wait for track to finish (approximate)
        await asyncio.sleep(len(text) * 0.08)  # Rough estimate
        
        # Remove track after playing
        session.pc.removeTrack(sender)
    
    async def handle_offer(self, session_id: str, offer: dict) -> dict:
        """Handle WebRTC offer from client."""
        session = self.sessions.get(session_id)
        if not session:
            # Create new session
            caller_id = offer.get("caller_id", "unknown")
            clinic_id = offer.get("clinic_id", "default")
            session = await self.create_session(clinic_id, caller_id)
            session_id = session.session_id
        
        # Set remote description
        await session.pc.setRemoteDescription(
            RTCSessionDescription(sdp=offer["sdp"], type=offer["type"])
        )
        
        # Create answer
        answer = await session.pc.createAnswer()
        await session.pc.setLocalDescription(answer)
        
        return {
            "session_id": session_id,
            "sdp": session.pc.localDescription.sdp,
            "type": session.pc.localDescription.type
        }
    
    async def handle_ice_candidate(self, session_id: str, candidate: dict):
        """Handle ICE candidate from client."""
        session = self.sessions.get(session_id)
        if session and session.pc:
            from aiortc import RTCIceCandidate
            ice = RTCIceCandidate(
                candidate=candidate["candidate"],
                sdpMid=candidate["sdpMid"],
                sdpMLineIndex=candidate["sdpMLineIndex"]
            )
            await session.pc.addIceCandidate(ice)
    
    async def end_session(self, session_id: str):
        """End a voice session."""
        session = self.sessions.pop(session_id, None)
        if session:
            session.state = CallState.ENDED
            if session.pc:
                await session.pc.close()
            logger.info(f"Session {session_id} ended")


# Global handler instance
voice_handler = WebRTCVoiceHandler()


# ============================================================
# SIGNALING SERVER (WebSocket)
# ============================================================

async def websocket_handler(request: web.Request):
    """WebSocket endpoint for WebRTC signaling."""
    clinic_id = request.query.get("clinic_id", "default")
    ws = web.WebSocketResponse()
    await ws.prepare(request)
    
    session_id = None
    
    async for msg in ws:
        if msg.type == aiohttp.WSMsgType.TEXT:
            try:
                data = json.loads(msg.data)
                msg_type = data.get("type")
                
                if msg_type == "offer":
                    # Incoming call offer
                    result = await voice_handler.handle_offer(
                        data.get("session_id", ""),
                        data
                    )
                    await ws.send_json({
                        "type": "answer",
                        "session_id": result["session_id"],
                        "sdp": result["sdp"],
                        "type": result["type"]
                    })
                    session_id = result["session_id"]
                
                elif msg_type == "ice-candidate":
                    await voice_handler.handle_ice_candidate(
                        data.get("session_id"),
                        data.get("candidate")
                    )
                
                elif msg_type == "hangup":
                    if session_id:
                        await voice_handler.end_session(session_id)
                    break
                
                elif msg_type == "transcript":
                    # STT result from client
                    session = voice_handler.sessions.get(session_id)
                    if session:
                        await voice_handler.process_caller_text(
                            session,
                            data.get("text", "")
                        )
                
            except Exception as e:
                logger.error(f"WebSocket error: {e}")
                await ws.send_json({"type": "error", "message": str(e)})
        
        elif msg.type == aiohttp.WSMsgType.ERROR:
            logger.error(f"WebSocket error: {ws.exception()}")
    
    if session_id:
        await voice_handler.end_session(session_id)
    
    return ws


# ============================================================
# HTTP ENDPOINTS
# ============================================================

async def start_call(request: web.Request):
    """Initiate an outbound WebRTC call."""
    data = await request.json()
    clinic_id = data.get("clinic_id", "default")
    caller_id = data.get("caller_id", "web_user")
    
    session = await voice_handler.create_session(clinic_id, caller_id)
    
    # Create offer
    offer = await session.pc.createOffer()
    await session.pc.setLocalDescription(offer)
    
    return web.json_response({
        "session_id": session.session_id,
        "sdp": session.pc.localDescription.sdp,
        "type": session.pc.localDescription.type
    })


async def handle_answer(request: web.Request):
    """Handle answer from callee."""
    data = await request.json()
    session_id = data.get("session_id")
    session = voice_handler.sessions.get(session_id)
    
    if session:
        await session.pc.setRemoteDescription(
            RTCSessionDescription(sdp=data["sdp"], type=data["type"])
        )
        return web.json_response({"status": "ok"})
    
    return web.json_response({"error": "Session not found"}, status=404)


async def get_ice_servers(request: web.Request):
    """Return STUN/TURN server configuration."""
    return web.json_response({
        "iceServers": [
            {"urls": "stun:stun.l.google.com:19302"},
            {"urls": "stun:stun1.l.google.com:19302"},
            # Add TURN servers here for production
        ]
    })


# ============================================================
# APPLICATION SETUP
# ============================================================

def create_webrtc_app() -> web.Application:
    """Create the WebRTC voice application."""
    app = web.Application()
    
    # WebSocket signaling
    app.router.add_get("/api/webrtc/signaling", websocket_handler)
    
    # HTTP endpoints
    app.router.add_post("/api/webrtc/start-call", start_call)
    app.router.add_post("/api/webrtc/answer", handle_answer)
    app.router.add_get("/api/webrtc/ice-servers", get_ice_servers)
    
    # Health check
    app.router.add_get("/health", lambda r: web.json_response({"status": "healthy"}))
    
    return app


# ============================================================
# INTEGRATION WITH MAIN APP
# ============================================================

def setup_webrtc_routes(main_app):
    """Add WebRTC routes to main FastAPI app."""
    # The WebSocket signaling runs on aiohttp
    # For FastAPI integration, we can mount the aiohttp app
    # or run as separate service
    pass


if __name__ == "__main__":
    # Run as standalone service
    app = create_webrtc_app()
    web.run_app(app, host="0.0.0.0", port=8080)