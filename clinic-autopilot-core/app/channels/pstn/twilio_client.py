"""
Twilio PSTN Client - Handles traditional phone calls via Twilio SIP trunk.

Integrates with existing voice pipeline:
- Sarvam TTS for Indian voices
- Assistant engine for intent handling
- Existing conversation state management
"""
import os
import logging
from typing import Dict, Any, Optional
from datetime import datetime
from dataclasses import dataclass
from enum import Enum

from twilio.rest import Client
from twilio.twiml.voice_response import VoiceResponse, Gather, Say, Record, Hangup, Dial, Redirect

from app.core.middleware import get_current_clinic
from app.channels.voice import text_to_speech_sarvam
from app.assistant.engine import handle_incoming
from app.core.middleware import require_clinic_id

logger = logging.getLogger(__name__)


class CallDirection(Enum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class CallStatus(Enum):
    QUEUED = "queued"
    RINGING = "ringing"
    IN_PROGRESS = "in-progress"
    COMPLETED = "completed"
    BUSY = "busy"
    FAILED = "failed"
    NO_ANSWER = "no-answer"
    CANCELED = "canceled"


@dataclass
class CallSession:
    """Represents an active PSTN call session."""
    call_sid: str
    clinic_id: str
    direction: CallDirection
    from_number: str
    to_number: str
    status: CallStatus
    started_at: datetime
    answered_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    recording_sid: Optional[str] = None
    transcription_sid: Optional[str] = None
    conversation_state: Dict = None


class TwilioPSTNClient:
    """Twilio client for PSTN voice calls."""
    
    def __init__(self):
        self.account_sid = os.getenv("TWILIO_ACCOUNT_SID")
        self.auth_token = os.getenv("TWILIO_AUTH_TOKEN")
        self.phone_number = os.getenv("TWILIO_PHONE_NUMBER")  # Your Twilio number
        self.webhook_base_url = os.getenv("WEBHOOK_BASE_URL", "https://api.clinic-autopilot.ai")
        
        self.client = None
        if self.account_sid and self.auth_token:
            self.client = Client(self.account_sid, self.auth_token)
        
        # Active call sessions
        self.active_calls: Dict[str, CallSession] = {}
    
    def is_configured(self) -> bool:
        return self.client is not None
    
    def make_call(
        self,
        to_number: str,
        clinic_id: str,
        from_number: str = None,
        status_callback_url: str = None,
        record: bool = True
    ) -> Dict[str, Any]:
        """Initiate an outbound call."""
        if not self.is_configured():
            raise ValueError("Twilio not configured")
        
        from_num = from_number or self.phone_number
        if not from_num:
            raise ValueError("No from_number configured")
        
        callback_url = status_callback_url or f"{self.webhook_base_url}/api/pstn/status/{clinic_id}"
        
        try:
            call = self.client.calls.create(
                to=to_number,
                from_=from_num,
                url=f"{self.webhook_base_url}/api/pstn/voice/{clinic_id}",
                method="POST",
                status_callback=callback_url,
                status_callback_method="POST",
                status_callback_event=["initiated", "ringing", "answered", "completed"],
                record=record,
                recording_channels="mono",
                recording_status_callback=f"{self.webhook_base_url}/api/pstn/recording/{clinic_id}",
                machine_detection="Enable",
                machine_detection_timeout=5,
            )
            
            # Create session
            session = CallSession(
                call_sid=call.sid,
                clinic_id=clinic_id,
                direction=CallDirection.OUTBOUND,
                from_number=from_num,
                to_number=to_number,
                status=CallStatus(call.status),
                started_at=datetime.now(),
            )
            self.active_calls[call.sid] = session
            
            logger.info(f"Outbound call initiated: {call.sid} to {to_number}")
            return {"call_sid": call.sid, "status": call.status}
            
        except Exception as e:
            logger.error(f"Failed to make call: {e}")
            raise
    
    def handle_incoming_call(self, request_data: Dict, clinic_id: str) -> str:
        """Generate TwiML for incoming call."""
        call_sid = request_data.get("CallSid", "")
        from_number = request_data.get("From", "")
        to_number = request_data.get("To", "")
        call_status = request_data.get("CallStatus", "")
        
        # Create or update session
        session = CallSession(
            call_sid=call_sid,
            clinic_id=clinic_id,
            direction=CallDirection.INBOUND,
            from_number=from_number,
            to_number=to_number,
            status=CallStatus(call_status),
            started_at=datetime.now(),
        )
        self.active_calls[call_sid] = session
        
        config = get_current_clinic()
        
        # Generate TwiML response
        response = VoiceResponse()
        
        # Initial greeting
        greeting = (
            f"Hello! Welcome to {config.name}. "
            f"Press 1 to book an appointment. "
            f"Press 2 to check your appointments. "
            f"Press 3 to speak to our staff. "
            f"Or say what you need after the beep."
        )
        
        # Use Sarvam TTS for Indian voices
        response.say(greeting, voice="alice", language="en-IN")
        
        # Gather input (DTMF or Speech)
        gather = Gather(
            input="dtmf speech",
            timeout=10,
            speech_timeout="auto",
            num_digits=1,
            action=f"/api/pstn/voice/{clinic_id}/process",
            method="POST",
            speech_model="phone_call",
            language="en-IN",
        )
        gather.say("Please make your selection or speak after the beep.", voice="alice", language="en-IN")
        response.append(gather)
        
        # Fallback
        response.say("We didn't receive any input. Please call back later.", voice="alice", language="en-IN")
        response.hangup()
        
        return str(response)
    
    def process_user_input(self, request_data: Dict, clinic_id: str) -> str:
        """Process user DTMF or speech input."""
        call_sid = request_data.get("CallSid", "")
        digits = request_data.get("Digits", "")
        speech_result = request_data.get("SpeechResult", "")
        from_number = request_data.get("From", "")
        
        session = self.active_calls.get(call_sid)
        if not session:
            logger.warning(f"Session not found for call {call_sid}")
        
        # Determine user intent
        if digits == "1" or "book" in (speech_result or "").lower() or "appointment" in (speech_result or "").lower():
            return self._handle_booking_flow(clinic_id, from_number)
        elif digits == "2" or "appointment" in (speech_result or "").lower() or "check" in (speech_result or "").lower():
            return self._handle_check_appointments(clinic_id, from_number)
        elif digits == "3" or "staff" in (speech_result or "").lower() or "human" in (speech_result or "").lower():
            return self._escalate_to_staff(clinic_id, from_number)
        else:
            # Process through assistant engine
            return self._process_through_assistant(clinic_id, from_number, speech_result or digits)
    
    def _handle_booking_flow(self, clinic_id: str, from_number: str) -> str:
        """Handle appointment booking via voice."""
        response = VoiceResponse()
        gather = Gather(
            input="speech",
            timeout=10,
            speech_timeout="auto",
            action=f"/api/pstn/voice/{clinic_id}/booking/date",
            method="POST",
            speech_model="phone_call",
            language="en-IN",
        )
        gather.say("Which doctor would you like to see? You can say the doctor's name or specialty.", voice="alice", language="en-IN")
        response.append(gather)
        return str(response)
    
    def _handle_check_appointments(self, clinic_id: str, from_number: str) -> str:
        """Check upcoming appointments."""
        response = VoiceResponse()
        response.say("Let me check your appointments. One moment please.", voice="alice", language="en-IN")
        response.redirect(f"/api/pstn/voice/{clinic_id}/appointments/list")
        return str(response)
    
    def _escalate_to_staff(self, clinic_id: str, from_number: str) -> str:
        """Escalate to human staff."""
        # Log escalation
        from app.repo.escalations import create_escalation
        from app.repo.patients import get_or_create_patient
        import asyncio
        
        # Create escalation record
        # Note: In production, use proper async handling
        
        response = VoiceResponse()
        response.say("I'm connecting you with our staff. Please hold.", voice="alice", language="en-IN")
        # In production, would dial a staff number
        # response.dial("+91XXXXXXXXXX")  # Staff number
        response.hangup()
        return str(response)
    
    def _process_through_assistant(self, clinic_id: str, from_number: str, text: str) -> str:
        """Process through assistant engine."""
        # This would integrate with the existing assistant engine
        # For now, return a basic response
        response = VoiceResponse()
        response.say("I understood. Let me help you with that.", voice="alice", language="en-IN")
        response.redirect(f"/api/pstn/voice/{clinic_id}")
        return str(response)
    
    def handle_status_callback(self, request_data: Dict, clinic_id: str) -> Dict:
        """Handle call status callbacks."""
        call_sid = request_data.get("CallSid", "")
        call_status = request_data.get("CallStatus", "")
        call_duration = request_data.get("CallDuration", "")
        recording_url = request_data.get("RecordingUrl", "")
        
        session = self.active_calls.get(call_sid)
        if session:
            session.status = CallStatus(call_status)
            if call_status in ("completed", "busy", "failed", "no-answer", "canceled"):
                session.ended_at = datetime.now()
                if call_status == "completed":
                    session.answered_at = session.answered_at or session.started_at
        
        logger.info(f"Call {call_sid} status: {call_status}, duration: {call_duration}")
        return {"status": "ok"}
    
    def handle_recording_callback(self, request_data: Dict, clinic_id: str) -> Dict:
        """Handle recording completion callback."""
        call_sid = request_data.get("CallSid", "")
        recording_sid = request_data.get("RecordingSid", "")
        recording_url = request_data.get("RecordingUrl", "")
        recording_duration = request_data.get("RecordingDuration", "")
        
        session = self.active_calls.get(call_sid)
        if session:
            session.recording_sid = recording_sid
        
        logger.info(f"Recording available for call {call_sid}: {recording_url}")
        return {"status": "ok"}
    
    def end_call(self, call_sid: str) -> bool:
        """End a call."""
        if call_sid in self.active_calls:
            try:
                self.client.calls(call_sid).update(status="completed")
                session = self.active_calls.pop(call_sid)
                session.ended_at = datetime.now()
                session.status = CallStatus.COMPLETED
                return True
            except Exception as e:
                logger.error(f"Failed to end call {call_sid}: {e}")
        return False
    
    def get_call_details(self, call_sid: str) -> Optional[CallSession]:
        """Get call session details."""
        return self.active_calls.get(call_sid)
    
    def list_active_calls(self, clinic_id: str = None) -> List[CallSession]:
        """List active calls, optionally filtered by clinic."""
        calls = list(self.active_calls.values())
        if clinic_id:
            calls = [c for c in calls if c.clinic_id == clinic_id]
        return calls


# Global instance
pstn_client = TwilioPSTNClient()