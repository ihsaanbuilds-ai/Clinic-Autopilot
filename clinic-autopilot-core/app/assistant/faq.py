"""FAQ responses for common clinic queries."""
from app.core.middleware import get_current_clinic
from app.repo.settings import get_setting

async def hours_reply(clinic_id: str = None) -> str:
    """Get clinic hours response."""
    config = get_current_clinic()
    
    hours_text = []
    day_names = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    
    for day_num in range(7):
        hours = config.working_hours.get(day_num)
        if hours and not hours.closed:
            open_str = hours.open.strftime("%I:%M %p").lstrip("0")
            close_str = hours.close.strftime("%I:%M %p").lstrip("0")
            hours_text.append(f"• {day_names[day_num]}: {open_str} – {close_str}")
        else:
            hours_text.append(f"• {day_names[day_num]}: Closed")
    
    return (
        f"🕐 *{config.name} - Clinic Hours*\n\n"
        + "\n".join(hours_text)
        + "\n\n💡 You can book appointments 24/7 via WhatsApp!"
    )

async def fees_reply(clinic_id: str = None) -> str:
    """Get consultation fees response."""
    config = get_current_clinic()
    
    # Try to get doctor-specific fees
    from app.repo.doctors import list_doctors
    doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
    
    if len(doctors) == 1:
        fee = doctors[0].fee_paise / 100
        return (
            f"💰 *Consultation Fee*\n\n"
            f"Dr. {doctors[0].name} ({doctors[0].specialty}): ₹{fee:,.0f}\n\n"
            f"💳 Payment: Cash, UPI, Card accepted at clinic."
        )
    else:
        lines = [f"💰 *Consultation Fees at {config.name}*\n"]
        for d in doctors:
            fee = d.fee_paise / 100
            lines.append(f"• Dr. {d.name} ({d.specialty}): ₹{fee:,.0f}")
        
        return "\n".join(lines) + "\n\n💳 Payment: Cash, UPI, Card accepted at clinic."

async def location_reply(clinic_id: str = None) -> str:
    """Get clinic location response."""
    config = get_current_clinic()
    
    address = config.clinic_address or "Not configured"
    phone = config.clinic_phone or "Not configured"
    maps_link = get_setting("google_maps_link", clinic_id) or ""
    
    response = (
        f"📍 *{config.name} - Location*\n\n"
        f"{address}\n"
        f"📞 {phone}\n"
    )
    
    if maps_link:
        response += f"\n🗺️ [Open in Google Maps]({maps_link})"
    
    return response

async def doctors_reply(clinic_id: str = None) -> str:
    """Get doctors list response."""
    from app.repo.doctors import list_doctors
    
    config = get_current_clinic()
    doctors = await list_doctors(active_only=True, clinic_id=clinic_id)
    
    if not doctors:
        return f"No doctors configured for {config.name} yet."
    
    lines = [f"👨‍⚕️ *Doctors at {config.name}*\n"]
    for d in doctors:
        fee = d.fee_paise / 100
        lines.append(
            f"• *Dr. {d.name}*\n"
            f"  Specialty: {d.specialty}\n"
            f"  Fee: ₹{fee:,.0f}\n"
            f"  Consultation: {d.consult_minutes} min"
        )
    
    return "\n\n".join(lines)

async def insurance_reply(clinic_id: str = None) -> str:
    """Get insurance info response."""
    config = get_current_clinic()
    insurance_info = get_setting("insurance_info", clinic_id) or (
        "We accept major insurance providers for cashless treatment. "
        "Please bring your insurance card and ID. "
        "For specific coverage details, contact our front desk."
    )
    
    return (
        f"🏥 *Insurance at {config.name}*\n\n"
        f"{insurance_info}\n\n"
        f"💡 For detailed queries, reply *'Speak to staff'*"
    )

async def parking_reply(clinic_id: str = None) -> str:
    """Get parking info response."""
    config = get_current_clinic()
    parking_info = get_setting("parking_info", clinic_id) or (
        "Limited parking available near the clinic. "
        "We recommend using public transport or ride-sharing."
    )
    
    return (
        f"🅿️ *Parking at {config.name}*\n\n"
        f"{parking_info}"
    )

async def general_faq_reply(intent: str, clinic_id: str = None) -> str:
    """Route to appropriate FAQ handler."""
    faq_map = {
        "faq_hours": hours_reply,
        "faq_fees": fees_reply,
        "faq_location": location_reply,
        "faq_doctors": doctors_reply,
        "faq_insurance": insurance_reply,
        "faq_parking": parking_reply,
    }
    
    handler = faq_map.get(intent)
    if handler:
        return await handler(clinic_id)
    
    return "I don't have information on that topic. Please try asking about hours, fees, location, or doctors."