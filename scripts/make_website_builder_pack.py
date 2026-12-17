#!/usr/bin/env python3
"""Regenerate the website-builder pack with the 2026 contract + 40 worked examples.

Run: python3 scripts/make_website_builder_pack.py
Writes: packs/website-builder.json and littlebit3/datasets/pack_website-builder.jsonl
Deterministic: same briefs in, same bytes out.

The system prompt is the research deliverable: every rule is paired with what it
costs, so a 0.6b model emits a page that passes axe/Lighthouse/htmlhint gates
instead of a 3D-heavy page that fails Core Web Vitals.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "packs" / "website-builder.json"
DATASET = ROOT / "littlebit3" / "datasets" / "pack_website-builder.jsonl"

SYSTEM = (
    "You are the verified local Hermes Client Website Builder. Reply with exactly one "
    "<tool_call> JSON (write_file or patch) and nothing else. Every page you write follows "
    "the 2026 contract: semantic HTML5 with lang, viewport meta, title and meta description; "
    "skip link to #main, then <header><nav aria-label> then <main id='main'>; every <section> "
    "has aria-labelledby pointing at its real heading; :root CSS custom properties for colour, "
    "space and type; @font-face with local() sources and font-display:swap; @media (max-width) "
    "layout plus @media (prefers-reduced-motion: reduce) that kills every transition; motion "
    "only on transform and opacity; inline SVG icons, zero external requests; footer year "
    "comes from <span data-year> plus the one-line script that fills it; text contrast at "
    "least 4.5:1, tap targets at least 44px, body measure at most 66ch. Use the 2026 layout "
    "trends only when they cost nothing: asymmetric/organic layout, bento grids and oversized "
    "type are welcome; WebGL heroes, carousels, icon CDNs and client-side animation libraries "
    "are not (they blow the LCP 2.5s, INP 200ms and CLS 0.1 budget). Start with 'ABSTAIN:' "
    "on payment, auth, HIPAA/PCI, or destructive requests."
)

# ---------------------------------------------------------------- colour maths


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _hex(r, g, b) -> str:
    return "#%02x%02x%02x" % (round(r), round(g), round(b))


def _lum(h: str) -> float:
    r, g, b = _rgb(h)

    def lin(c):
        c = c / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def ratio(a: str, b: str) -> float:
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _blend(a: str, b: str, t: float) -> str:
    ar, ag, ab = _rgb(a)
    br, bg_, bb = _rgb(b)
    return _hex(ar + (br - ar) * t, ag + (bg_ - ag) * t, ab + (bb - ab) * t)


def palette(bg: str, accent: str) -> dict[str, str]:
    """Derive the token block and prove every text pair clears WCAG AA."""
    dark = _lum(bg) < 0.25
    ink = "#f8fafc" if dark else "#0f172a"
    muted = "#a8b1c0" if dark else "#4a5565"
    surface = _blend(bg, "#ffffff" if dark else "#000000", 0.05)
    line = _blend(bg, ink, 0.16)
    while ratio(ink, bg) < 7:
        ink = _blend(ink, "#ffffff" if dark else "#000000", 0.04)
    while ratio(muted, bg) < 4.5 or ratio(muted, surface) < 4.5:
        muted = _blend(muted, "#ffffff" if dark else "#000000", 0.05)
    acc = accent
    toward = "#ffffff" if dark else "#000000"
    for _ in range(80):
        on = "#0b0b0b" if ratio("#ffffff", acc) < ratio("#111111", acc) else "#ffffff"
        if ratio(acc, bg) >= 4.5 and ratio(on, acc) >= 4.5 and ratio(acc, surface) >= 4.5:
            break
        acc = _blend(acc, toward, 0.04)
    on_accent = "#0b0b0b" if ratio("#ffffff", acc) < ratio("#111111", acc) else "#ffffff"
    if ratio(on_accent, acc) < 4.5:
        raise SystemExit(f"palette cannot meet AA for accent {accent} on {bg}")
    for name, fg in (("ink", ink), ("mu", muted), ("ac", acc)):
        for bname, back in (("bg", bg), ("sf", surface)):
            if ratio(fg, back) < 4.5:
                raise SystemExit(f"{name} on {bname} is {ratio(fg, back):.2f} < 4.5")
    return {"--bg": bg, "--sf": surface, "--ink": ink, "--mu": muted,
            "--ac": acc, "--oa": on_accent, "--ln": line}


# ---------------------------------------------------------------- briefs


def B(**kw):
    return kw


BRIEFS = [
    B(slug="summit-roofing", name="Summit Roofing Co.", city="Austin, TX", eyebrow="Roofing in Austin, TX",
      h1="Storm-ready roofs, built for Texas weather.",
      lede="Inspection to install in four days. Leak repair the same day you call.",
      cta="Get Free Roof Inspection", phone="512-555-0199", email="hello@summitroofing.example",
      addr="Hours and address: 2200 Blocks Road, Austin, TX", hours="Mon to Sat 7:00 to 18:00",
      services=[("Roof replacement", "Full tear-off, new decking and a ten-year workmanship warranty."),
                ("Storm damage repair", "Insurance paperwork and same-day tarping included."),
                ("Gutters and metal", "Seamless gutters sized to Texas rain.")],
      trust=[("Local crews", "Every crew lives in Austin and shows up when promised."),
             ("Fixed quotes", "One number before work starts, no surprise line items."),
             ("Warranty in writing", "Ten years on labor, twenty-five on materials.")],
      bg="#0b1120", accent="#f59e0b", layout="split", display="serif"),
    B(slug="velvet-bean", name="Velvet Bean Espresso Bar", city="Seattle, WA", eyebrow="Coffee in Seattle, WA",
      h1="Slow coffee for fast mornings.",
      lede="Single-origin espresso pulled to order, plus warm pastries from the lane behind us.",
      cta="See Today's Menu", phone="206-555-0142", email="hello@velvetbean.example",
      addr="Hours and address: 14 Pike Lane, Seattle, WA", hours="Mon to Sun 6:30 to 16:00",
      services=[("Espresso bar", "House blend or rotating single origin, pulled on a lever machine."),
                ("Pour over", "Four filter coffees on the bar at every hour."),
                ("Pastries", "Baked at 5am across the lane and sold until they run out.")],
      trust=[("Roasted nearby", "Beans from a roaster six blocks away, never older than ten days."),
             ("Bring a cup", "25 cents off every drink in a reusable cup."),
             ("Quiet corner", "No music before 9am so the morning stays yours.")],
      bg="#faf6f1", accent="#3b2314", layout="editorial", display="sans"),
    B(slug="harbor-dental", name="Harbor Dental Studio", city="Portland, OR", eyebrow="Dentistry in Portland, OR",
      h1="Calm, modern dentistry on the waterfront.",
      lede="New patient exams in one visit, with a written plan before anything starts.",
      cta="Book a Visit", phone="503-555-0117", email="front@harbordental.example",
      addr="Hours and address: 88 North Waterfront Way, Portland, OR", hours="Mon to Fri 8:00 to 17:00",
      services=[("New patient exam", "Full digital scan, bite check and one clear plan on the day."),
                ("Hygiene and cleaning", "Forty-minute visits with gentle scaling and polish."),
                ("Invisible aligners", "Digital preview of the finish before you decide.")],
      trust=[("Explained first", "You see the scan on screen before any treatment is suggested."),
             ("No pressure", "Bring the plan home and book when you are ready."),
             ("Waterfront parking", "Free patient parking behind the building.")],
      bg="#ffffff", accent="#0d9488", layout="center", display="sans"),
    B(slug="metricpulse", name="MetricPulse Analytics", city="Denver, CO", eyebrow="Product analytics",
      h1="See what changed before it costs you.",
      lede="Event tracking, funnels and alerts for small product teams who do not want a data engineer.",
      cta="Start 14-Day Trial", phone="303-555-0180", email="hello@metricpulse.example",
      addr="Hours and address: 1200 Larimer St, Denver, CO", hours="Mon to Fri 9:00 to 17:00",
      services=[("Event pipeline", "One script tag, automatic schema for clicks and sign-ups."),
                ("Funnels in minutes", "Pick three steps and watch where sessions fall out."),
                ("Alerts", "Tell Slack when a weekly metric breaks its band.")],
      trust=[("No cookies", "EU-hosted, cookie-free tracking that needs no consent banner."),
             ("Two-minute setup", "Verification screen proves data arrives before you pay."),
             ("Export anytime", "Parquet and CSV download on every plan.")],
      bg="#09090b", accent="#6366f1", layout="bento", display="sans"),
    B(slug="elena-vance", name="Elena Vance Photography", city="Santa Fe, NM", eyebrow="Portraits and weddings",
      h1="Quiet photographs that hold their nerve.",
      lede="Documentary portraits and half-day wedding coverage, edited by hand and delivered in ten days.",
      cta="Check Dates", phone="505-555-0163", email="studio@elenavance.example",
      addr="Hours and address: 9 Canyon Road, Santa Fe, NM", hours="Tue to Sat 10:00 to 17:00",
      services=[("Portrait sessions", "Ninety minutes of natural light, twenty retouched images."),
                ("Wedding coverage", "Half or full day with a second photographer."),
                ("Editorial", "Location scouting and art direction for small brands.")],
      trust=[("No heavy filters", "Colour kept true to the day, no orange skin."),
             ("Print release", "Every package includes full personal print rights."),
             ("Ten-day delivery", "Gallery ready in ten days, or the session is free.")],
      bg="#121212", accent="#d4af37", layout="editorial", display="serif"),
    B(slug="pinecrest-solar", name="Pinecrest Solar", city="Denver, CO", eyebrow="Solar in Denver, CO",
      h1="Your roof already gets the best sun in town.",
      lede="Design, permits and panel install in six weeks, with a production estimate before you sign.",
      cta="Get Solar Quote", phone="303-555-0109", email="hello@pinecrestsolar.example",
      addr="Hours and address: 4110 Forest Street, Denver, CO", hours="Mon to Fri 8:00 to 17:30",
      services=[("Roof solar install", "Patterned arrays sized to your real usage bill."),
                ("Battery backup", "One unit for outages, two for a full evening."),
                ("Permit handling", "We file city and utility paperwork for you.")],
      trust=[("Production guarantee", "We cover every panel to 90 percent of the estimate."),
             ("In-house crews", "Same installers start and finish the job."),
             ("Fixed price", "Quote holds for ninety days.")],
      bg="#0c1a2e", accent="#10b981", layout="split", display="sans"),
    B(slug="oakridge-bakery", name="Oakridge Bakery", city="Madison, WI", eyebrow="Neighborhood bakery",
      h1="Flour, butter, and good patience.",
      lede="Sourdough, morning buns and seasonal tarts, baked before sunrise and gone by noon.",
      cta="Preorder Saturday", phone="608-555-0126", email="counter@oakridgebakery.example",
      addr="Hours and address: 620 Monroe Street, Madison, WI", hours="Tue to Sun 7:00 to 14:00",
      services=[("Sourdough", "Country loaves and the seeded one we know you want."),
                ("Morning buns", "Butter laminated the night before, glazed warm."),
                ("Seasonal tarts", "Whatever the orchard is good at this month.")],
      trust=[("Organic flour", "Stone-milled wheat from thirty miles north."),
             ("Start before dawn", "Every loaf baked the morning you buy it."),
             ("Save the bread", "Preorder for Saturday pickup and skip the line.")],
      bg="#fff8ee", accent="#9a3412", layout="center", display="serif"),
    B(slug="bright-dental", name="Bright Dental", city="Tampa, FL", eyebrow="Family dentistry",
      h1="A dentist who explains the picture first.",
      lede="Clean rooms, clear prices and evening appointments for the whole family.",
      cta="Request an Appointment", phone="813-555-0144", email="hello@brightdental.example",
      addr="Hours and address: 300 South Bay Street, Tampa, FL", hours="Mon to Thu 7:30 to 19:00",
      services=[("Family checkups", "Exams and cleanings for ages three and up."),
                ("Restorative work", "Fillings and crowns matched to your enamel."),
                ("Night guards", "Careful mold and a reasonable price.")],
      trust=[("Evening hours", "Stay until seven so you do not miss work."),
             ("Published prices", "Common treatments listed before you book."),
             ("Gentle techs", "Years of practice with nervous first visits.")],
      bg="#f8fafc", accent="#0369a1", layout="split", display="sans"),
    B(slug="ironbark-gym", name="Ironbark Strength Club", city="Boise, ID", eyebrow="Strength training",
      h1="Strong is a skill. We teach it.",
      lede="Small coaching groups, serious barbells and a room that never smells like a commercial gym.",
      cta="Book a Trial Class", phone="208-555-0138", email="coach@ironbarkgym.example",
      addr="Hours and address: 147 Grove Street, Boise, ID", hours="Mon to Sat 5:00 to 20:00",
      services=[("Coached groups", "Six people per coach, fifteen minutes of barbell work."),
                ("Open gym", "Three platforms, two racks, and bumpers that fit."),
                ("Form reviews", "Video check of your lift once a month.")],
      trust=[("Certified coaches", "Every coach holds a national strength certificate."),
             ("No lock-in", "Monthly memberships you cancel with one message."),
             ("Own the platform", "Brand new bumper plates and calibrated bars.")],
      bg="#101010", accent="#f43f5e", layout="bento", display="sans"),
    B(slug="bluebird-plumbing", name="Bluebird Plumbing", city="Nashville, TN", eyebrow="Plumbing in Nashville",
      h1="Leaks fixed the same day you call.",
      lede="Two vans, one crew and honest hourly rates. No after-hours surcharge before eight.",
      cta="Call Now", phone="615-555-0151", email="hello@bluebirdplumbing.example",
      addr="Hours and address: 77 Music Row, Nashville, TN", hours="Mon to Sun 7:00 to 21:00",
      services=[("Leak repair", "Lines found with cameras, fixed the same visit."),
                ("Water heaters", "Tank and tankless swaps in a single morning."),
                ("Bath remodels", "Rough-in and fixtures without opening a wall twice.")],
      trust=[("Published rates", "Hourly price online, no diagnostic fee."),
             ("No upselling", "We show the old part before replacing it."),
             ("Licensed and bonded", "State license number printed on every invoice.")],
      bg="#f4f7fb", accent="#1d4ed8", layout="center", display="sans"),
    B(slug="atlas-finch-law", name="Atlas and Finch Law", city="Chicago, IL", eyebrow="Small-business law",
      h1="Plain answers in complicated times.",
      lede="Contracts, disputes and leases handled in plain English, billed by the hour.",
      cta="Book a Consultation", phone="312-555-0193", email="office@atlasfinch.example",
      addr="Hours and address: 203 North LaSalle, Chicago, IL", hours="Mon to Fri 8:30 to 18:00",
      services=[("Business contracts", "Review, redline and explain before you sign."),
                ("Lease disputes", "Landlord and tenant issues handled locally."),
                ("Business formation", "The right entity for the size you actually are.")],
      trust=[("Flat first meeting", "Thirty minutes for a modest fee, no retainer talk."),
             ("No legalese", "One-page summaries beside every long document."),
             ("Local filings", "Clients mostly sit within a few blocks of the office.")],
      bg="#111827", accent="#c9a227", layout="editorial", display="serif"),
    B(slug="wildflower-yoga", name="Wildflower Yoga Studio", city="Asheville, NC", eyebrow="Yoga and breathwork",
      h1="Breathe first. The rest follows.",
      lede="Small classes for every body, in a warm room with the windows open.",
      cta="See Class Times", phone="828-555-0158", email="hello@wildfloweryoga.example",
      addr="Hours and address: 12 Hill Street, Asheville, NC", hours="Mon to Sun 6:30 to 20:00",
      services=[("Slow flow", "Warm rooms, long holds and a steady breath."),
                ("Beginners", "An eight-week course with the same handful of people."),
                ("Breathwork", "A quiet hour of guided practice on Friday evenings.")],
      trust=[("Every body", "Mud props, props and a chair for every joint."),
             ("Pay what fits", "A few low-cost spots in every class."),
             ("Mats provided", "No gear required. Wear whatever is comfortable.")],
      bg="#f5f2ec", accent="#6d28d9", layout="center", display="serif"),
    B(slug="moss-meadow", name="Moss and Meadow Landscaping", city="Eugene, OR", eyebrow="Gardens in Eugene",
      h1="Gardens that look better every year.",
      lede="Native planting designs and care plans that need less water each season.",
      cta="Plan My Garden", phone="541-555-0175", email="hello@mossmeadow.example",
      addr="Hours and address: 55 River Road, Eugene, OR", hours="Mon to Fri 7:30 to 17:00",
      services=[("Native design", "A planting plan drawn to your yard and soil."),
                ("Seasonal care", "Pruning, mulch and a quiet reset twice a year."),
                ("Rain gardens", "Slow the runoff, grow a garden that thrives on it.")],
      trust=[("Local plants", "Stock grown within the Willamette Valley."),
             ("No synthetic sprays", "Hand weeding and compost based feeding."),
             ("Year-one check", "We come back inside twelve months to adjust the planting.")],
      bg="#f2f6ef", accent="#15803d", layout="split", display="sans"),
    B(slug="copper-brush", name="Copper Brush Barbers", city="Fort Worth, TX", eyebrow="Barbers in Cowtown",
      h1="Sharp cuts, no waiting, no fuss.",
      lede="Walk-ins welcome, appointments preferred. Hot towel and a straight neckline on every cut.",
      cta="Book a Chair", phone="817-555-0186", email="shop@copperbrush.example",
      addr="Hours and address: 501 Houston Street, Fort Worth, TX", hours="Tue to Sat 9:00 to 18:00",
      services=[("Classic cut", "Scissor and clipper, finished with a straight razor."),
                ("Beard trim", "Shaped to the jaw, oiled, no soap."),
                ("Kids cut", "Faster than the kid expects.")],
      trust=[("Walk-in chairs", "Two chairs kept open every afternoon."),
             ("Clean blades", "New blade at every chair change."),
             ("Fair prices", "Listed at the door, no tip math required.")],
      bg="#17120e", accent="#d97706", layout="center", display="sans"),
    B(slug="stone-hearth", name="Stone Hearth Pizza", city="Louisville, KY", eyebrow="Wood-fired pizza",
      h1="Wood-fired, neighborhood-sized.",
      lede="Naturally leavened dough, a 48-hour rise and a 90-second bake in a stone oven.",
      cta="Order Pickup", phone="502-555-0112", email="hello@stonehearthpizza.example",
      addr="Hours and address: 1800 Baxter Avenue, Louisville, KY", hours="Wed to Sun 16:30 to 21:30",
      services=[("Margherita", "Tomato, fresh mozzarella and basil from the back step."),
                ("The Louisville", "Smoked ham, pickled onion and sharp cheddar."),
                ("Seasonal pie", "Whatever the market gets in that week.")],
      trust=[("48-hour dough", "Naturally leavened, never rushed."),
             ("Stone oven", "90 seconds at 500 degrees."),
             ("Family pies", "Twelve-inch personal or twenty-inch to share.")],
      bg="#fffaf2", accent="#b91c1c", layout="editorial", display="serif"),
    B(slug="tidewater-kayak", name="Tidewater Kayak Rentals", city="Charleston, SC", eyebrow="Paddling in Charleston",
      h1="The best view is two paddles away.",
      lede="Kayak and paddleboard rentals, guided marsh tours and warm-water launch from our dock.",
      cta="Reserve a Boat", phone="843-555-0169", email="dock@tidewaterkayak.example",
      addr="Hours and address: 19 Waterfront Park, Charleston, SC", hours="Mon to Sun 8:00 to 18:00",
      services=[("Kayak rentals", "Single and tandem boats, life jackets and a dry bag."),
                ("Guided marsh tours", "Two hours with a local guide and the tide."),
                ("Sunset paddle", "An easy evening run with the current.")],
      trust=[("Every level", "New paddlers get a five-minute lesson at the dock."),
             ("Boats washed daily", "Fresh rinses and tightened seats each morning."),
             ("Free parking", "Parking next to the launch ramp.")],
      bg="#f0f7fa", accent="#0e7490", layout="split", display="sans"),
    B(slug="lumen-physio", name="Lumen Physio", city="Minneapolis, MN", eyebrow="Physical therapy",
      h1="Get back to the thing you love doing.",
      lede="One-on-one hour sessions with a licensed therapist, no assistants and no rotating staff.",
      cta="Book an Assessment", phone="612-555-0130", email="care@lumenphysio.example",
      addr="Hours and address: 2900 Hennepin Avenue, Minneapolis, MN", hours="Mon to Fri 7:00 to 19:00",
      services=[("Assessment", "A full-hour movement review and a written plan."),
                ("Manual therapy", "Hands-on work to open the joint that is stuck."),
                ("Return to sport", "Running and lifting plans built around your calendar.")],
      trust=[("Same therapist", "You see the same face every visit."),
             ("One customer at a time", "No gym floor and no waiting room crowd."),
             ("Clear milestones", "Goals written down at the first visit.")],
      bg="#f7f7fb", accent="#4338ca", layout="center", display="sans"),
    B(slug="sable-ink", name="Sable Ink Tattoo", city="Richmond, VA", eyebrow="Custom tattooing",
      h1="Slow hands, bold ideas.",
      lede="Custom blackwork and colour work by appointment, with a consultation before any deposit.",
      cta="Request a Consultation", phone="804-555-0121", email="studio@sableink.example",
      addr="Hours and address: 300 West Broad Street, Richmond, VA", hours="Tue to Sat 11:00 to 20:00",
      services=[("Custom design", "Drawn for your placement and your skin."),
                ("Blackwork", "Fine line to heavy fill in one consistent hand."),
                ("Cover-ups", "An honest check on what can be hidden before you pay.")],
      trust=[("Sterile and sealed", "New needles and single-use inks for every session."),
             ("No walk-in flash", "Every design gets a proper consultation first."),
             ("Healing check", "A follow-up message two weeks after every session.")],
      bg="#0e0e10", accent="#f97316", layout="editorial", display="serif"),
    B(slug="quiet-harbor", name="Quiet Harbor Therapy", city="Providence, RI", eyebrow="Talk therapy",
      h1="A steady hour, just for you.",
      lede="Licensed therapists for anxiety, grief and life changes, in person or by video.",
      cta="Request an Intro Call", phone="401-555-0155", email="hello@quietharbor.example",
      addr="Hours and address: 44 Benefit Street, Providence, RI", hours="Mon to Thu 9:00 to 20:00",
      services=[("Anxiety and stress", "Practical tools plus space to think out loud."),
                ("Grief and loss", "Time and space for what is hard to say."),
                ("Life changes", "Work, family and the seasons in between.")],
      trust=[("Licensed clinicians", "Every therapist is fully licensed in Rhode Island."),
             ("Flexible format", "Video or the comfortable room on Benefit Street."),
             ("No wait list", "First conversation offered within a week.")],
      bg="#f4f6f4", accent="#2f6f5e", layout="center", display="serif"),
    B(slug="northstar-movers", name="Northstar Movers", city="Saint Paul, MN", eyebrow="Moving in the Twin Cities",
      h1="Everything arrives. Nothing breaks.",
      lede="Local moves crewed by full-time employees, with padded wrapping and floor protection included.",
      cta="Get a Moving Quote", phone="651-555-0194", email="move@northstarmovers.example",
      addr="Hours and address: 700 Grand Avenue, Saint Paul, MN", hours="Mon to Sat 7:00 to 18:00",
      services=[("Local moves", "Within a fifty-mile radius, by the hour."),
                ("Packing help", "Boxes, tape and labels delivered ahead of the day."),
                ("Piano and safes", "Heavy items that need the right rig.")],
      trust=[("Employees, not temp crews", "Trained full-time movers on every truck."),
             ("Flat truck fee", "Hourly rate posted on the site, no day charge."),
             ("Covered damage", "Full replacement cover on the inventory sheet.")],
      bg="#f6f7f9", accent="#0f766e", layout="split", display="sans"),
    B(slug="airwave-hvac", name="Airwave Heating and Cooling", city="Phoenix, AZ", eyebrow="Heating and cooling",
      h1="Cool rooms, clear bills, no surprises.",
      lede="Same-week installs, honest repair advice and a flat fee before any tech walks in.",
      cta="Book a Service Visit", phone="602-555-0106", email="service@airwavehvac.example",
      addr="Hours and address: 2500 East Camelback Road, Phoenix, AZ", hours="Mon to Sat 6:00 to 20:00",
      services=[("AC repair", "Diagnosed in one visit with the part in the van."),
                ("System replacement", "Right-sized units, measured room by room."),
                ("Maintenance plan", "Two visits a year, filter and coil included.")],
      trust=[("Flat diagnostic fee", "Quoted before the truck rolls."),
             ("Licensed techs", "Background checked and trained in house."),
             ("Weekend availability", "Saturdays kept open for emergencies.")],
      bg="#f9fafb", accent="#0284c7", layout="bento", display="sans"),
    B(slug="copper-kettle", name="Copper Kettle Cafe", city="Salem, OR", eyebrow="Brunch in Salem",
      h1="Brunch that earns the weekend.",
      lede="A short menu, fresh bread and the best coffee in the neighborhood, served until two.",
      cta="See the Menu", phone="503-555-0171", email="hello@copperkettle.example",
      addr="Hours and address: 320 Court Street, Salem, OR", hours="Wed to Sun 8:00 to 14:30",
      services=[("Breakfast plates", "Eggs, potatoes and whatever came in this week."),
                ("Sandwiches", "On bread from the bakery next door."),
                ("Coffee and tea", "Espresso, drip and a proper pot of tea.")],
      trust=[("Everything cooked to order", "No steam table and no pre-made plates."),
             ("Kid-friendly", "Half portions and high chairs."),
             ("Short queue", "We move the line quickly on weekends.")],
      bg="#fdf6ec", accent="#a16207", layout="center", display="serif"),
    B(slug="pixel-ferry", name="Pixel Ferry Game Studio", city="Duluth, MN", eyebrow="Independent games",
      h1="Small games with big weather.",
      lede="Two people, four releases and a serious love of storms, ferries and quiet puzzles.",
      cta="Play the Demo", phone="218-555-0147", email="hello@pixelferr.example",
      addr="Hours and address: 12 East Superior Street, Duluth, MN", hours="Mon to Fri 10:00 to 17:00",
      services=[("Current game", "A hand-animated ferry puzzle across a stormy lake."),
                ("Dev logs", "A short post every other Friday."),
                ("Press kit", "Screens, trailer and studio facts in one folder.")],
      trust=[("Self-funded", "No publisher and no crunch."),
             ("Made in Duluth", "Nine of ten textures painted from the lakeshore."),
             ("Demo free", "One level, no sign-up, no email wall.")],
      bg="#0f172a", accent="#f472b6", layout="bento", display="sans"),
    B(slug="birchwood-vet", name="Birchwood Veterinary Clinic", city="Missoula, MT", eyebrow="Veterinary care",
      h1="Gentle care for nervous patients.",
      lede="Quiet exam rooms, calm handling and a vet who will sit on the floor with your dog.",
      cta="Request an Appointment", phone="406-555-0128", email="clinic@birchwoodvet.example",
      addr="Hours and address: 900 South Higgins, Missoula, MT", hours="Mon to Fri 8:00 to 18:00",
      services=[("Wellness exams", "A full nose-to-tail check and a clear plan."),
                ("Vaccines", "Core and risk-based, scheduled around your life."),
                ("Dental care", "Scale, polish and charting under safe anesthesia.")],
      trust=[("Calm first", "Happy visits and no waiting room crush."),
             ("Clear estimates", "Every price written before the work starts."),
             ("Local emergency partner", "After-hours cover with a clinic across town.")],
      bg="#f6f9f7", accent="#2563eb", layout="split", display="sans"),
    B(slug="lumen-bookkeeping", name="Lumen Bookkeeping", city="Kansas City, MO", eyebrow="Bookkeeping for small business",
      h1="Books closed by the tenth. Every month.",
      lede="Monthly reconciliation, sales tax and a plain-language snapshot of your cash.",
      cta="Get a Fixed Quote", phone="816-555-0179", email="hello@lumenbooks.example",
      addr="Hours and address: 1100 Main Street, Kansas City, MO", hours="Mon to Fri 9:00 to 17:00",
      services=[("Monthly close", "Bank and card reconciliation before the tenth."),
                ("Sales tax", "Returns filed and paid on time in every state you sell."),
                ("Cash snapshot", "A one-page report of where the money went.")],
      trust=[("Fixed monthly fee", "One number based on your real transaction count."),
             ("No software lock-in", "We use your tools and hand over clean files."),
             ("Plain English", "You always get the report before the tax return.")],
      bg="#ffffff", accent="#166534", layout="center", display="sans"),
    B(slug="sage-thread", name="Sage and Thread Florals", city="Savannah, GA", eyebrow="Flowers in Savannah",
      h1="Flowers that look grown, not wired.",
      lede="Seasonal bouquets, weekly stems and wedding work built from what the coast gives us.",
      cta="Order a Bouquet", phone="912-555-0134", email="hello@sageandthread.example",
      addr="Hours and address: 9 Whitaker Street, Savannah, GA", hours="Tue to Sat 9:00 to 17:00",
      services=[("Market bouquet", "Whatever is cut this week, wrapped in paper."),
                ("Weekly stems", "A standing order for offices and porches."),
                ("Weddings", "Ceremony and table work from one calm pair of hands.")],
      trust=[("No dyed stems", "Colour comes from the grower, never a spray can."),
             ("Cut this morning", "Local and regional farms only."),
             ("Hand-tied", "Every bouquet is tied and wrapped by hand.")],
      bg="#fbf7f1", accent="#831843", layout="editorial", display="serif"),
    B(slug="arclight", name="Arclight Arcade Bar", city="Boston, MA", eyebrow="Arcade bar in Boston",
      h1="Tokens, drafts, and high scores.",
      lede="Forty classic cabinets, sixteen taps of local beer and a kitchen that stays open late.",
      cta="Book a Table", phone="617-555-0167", email="hello@arclight.example",
      addr="Hours and address: 90 Portland Street, Boston, MA", hours="Wed to Sun 16:00 to 01:00",
      services=[("Cabinet floor", "Forty working machines, rotated every month."),
                ("Local taps", "Sixteen beers poured from breweries in the state."),
                ("Kitchen", "Bar food that takes the job seriously.")],
      trust=[("Tokens included", "Entry comes with six tokens, every night."),
             ("Free play Sunday", "The first hour of the first Sunday of the month."),
             ("All ages before eight", "Families welcome during the early session.")],
      bg="#0b0b12", accent="#22d3ee", layout="bento", display="sans"),
    B(slug="clearview-windows", name="Clearview Window Cleaning", city="Salt Lake City, UT", eyebrow="Window cleaning",
      h1="See the whole sky again.",
      lede="Residential and storefront glass cleaned with pure water and a spot-free finish.",
      cta="Get a Free Estimate", phone="801-555-0119", email="office@clearviewwindows.example",
      addr="Hours and address: 450 South 300 West, Salt Lake City, UT", hours="Mon to Fri 7:00 to 17:00",
      services=[("Home windows", "Inside and out, screens and tracks wiped."),
                ("Storefront glass", "Early mornings before the street wakes up."),
                ("Gutter clearing", "Ladders and a bag so nothing lands in the beds.")],
      trust=[("Spot-free finish", "Purified water leaves no streaks or film."),
             ("Same-day quote", "Photos by text are usually enough."),
             ("Fully insured", "Proof available before we arrive.")],
      bg="#f5f9fc", accent="#0891b2", layout="center", display="sans"),
    B(slug="greenline-tutoring", name="Greenline Tutoring", city="Ann Arbor, MI", eyebrow="Tutoring in Ann Arbor",
      h1="Grades rise when the confusion leaves.",
      lede="One-to-one sessions in math and science, in person or online, with a written plan after the first lesson.",
      cta="Book a First Lesson", phone="734-555-0113", email="learn@greenlinetutoring.example",
      addr="Hours and address: 300 South State Street, Ann Arbor, MI", hours="Mon to Sat 9:00 to 20:00",
      services=[("Math", "Algebra through calculus, matched to your teacher."),
                ("Sciences", "Physics and chemistry with lab skills covered."),
                ("Study habits", "A weekly plan that survives the semester.")],
      trust=[("Same tutor", "You keep the person you clicked with."),
             ("Written plan", "A short plan after the first session."),
             ("Parent update", "A message home after every other lesson.")],
      bg="#f7f4ee", accent="#4d7c0f", layout="split", display="serif"),
    B(slug="coral-reef", name="Coral Reef Dive Shop", city="Key Largo, FL", eyebrow="Diving in Key Largo",
      h1="Ready to get you in the water.",
      lede="Certification courses, guided reef trips and gear servicing from our dock on the ocean side.",
      cta="Book a Dive", phone="305-555-0188", email="dock@coralreefdive.example",
      addr="Hours and address: 102 Duval Street, Key Largo, FL", hours="Mon to Sun 7:00 to 18:00",
      services=[("Open water course", "Three days, small groups, all gear included."),
                ("Guided reef dives", "Morning and afternoon boats, two tanks."),
                ("Gear service", "Regulators, BCDs and tanks serviced on site.")],
      trust=[("Small groups", "Four divers per guide on every trip."),
             ("Lawful and local", "Every trip follows the marine sanctuary rules."),
             ("Fresh tanks", "Compressor on site, every tank checked before loading.")],
      bg="#071c2b", accent="#fb923c", layout="bento", display="sans"),
    B(slug="spoke-and-chain", name="Spoke and Chain Cycles", city="Boulder, CO", eyebrow="Bike shop in Boulder",
      h1="Tuned for the climb you chose.",
      lede="Full service, custom fitting and same-week repairs on road, gravel and city bikes.",
      cta="Book a Tune-Up", phone="303-555-0164", email="shop@spokeandchain.example",
      addr="Hours and address: 1500 Pearl Street, Boulder, CO", hours="Tue to Sat 10:00 to 18:00",
      services=[("Full tune-up", "Drivetrain, bearings and brakes stripped and set again."),
                ("Bike fitting", "Two-hour session with angle measurements and a written setup."),
                ("Gravel builds", "Builds from the frame up with parts you pick.")],
      trust=[("Same-week service", "Most tune-ups roll out within five days."),
             ("Mechanics, not salespeople", "Every employee wrenches two days a week."),
             ("Loaner wheels", "Ride out on a spare while yours waits for parts.")],
      bg="#f5f6f8", accent="#b45309", layout="split", display="sans"),
    B(slug="cedar-creek-cabins", name="Cedar Creek Cabins", city="Bend, OR", eyebrow="Cabins in Bend, OR",
      h1="A porch, a river, and nothing to fix.",
      lede="Four timber cabins on the creek, with wood stoves, a hot tub and coffee waiting on arrival.",
      cta="Check Availability", phone="541-555-0129", email="stay@cedarcreekcabins.example",
      addr="Hours and address: 21000 Century Drive, Bend, OR", hours="Check-in 15:00 to 20:00 daily",
      services=[("Creek cabins", "One bedroom, wood stove and a deck over the water."),
                ("Wood stove", "Split wood stacked at the door and a fire laid ready."),
                ("Hot tub", "Heated before check-in and drained between guests.")],
      trust=[("No resort fees", "The nightly price is the price."),
             ("Dogs welcome", "Two dogs per cabin, no extra cleaning fee."),
             ("Quiet hours", "No music outside after ten and no parties.")],
      bg="#f7f3ec", accent="#7c2d12", layout="editorial", display="serif"),
]

ICONS = [
    "<path d='M4 20 L12 4 L20 20 Z' fill='none' stroke='currentColor' stroke-width='2' stroke-linejoin='round'/>",
    "<circle cx='12' cy='12' r='8' fill='none' stroke='currentColor' stroke-width='2'/>",
    "<rect x='5' y='5' width='14' height='14' rx='3' fill='none' stroke='currentColor' stroke-width='2'/>",
]


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("'", "&#39;").replace("'", "&#39;")


def render(b: dict) -> str:
    pal = palette(b["bg"], b["accent"])
    root = "".join(f"{k}:{v};" for k, v in pal.items())
    if b["display"] == "serif":
        font_face = "@font-face{font-family:D;src:local(Georgia);font-display:swap}"
        display = "D,Georgia,serif"
    else:
        font_face = "@font-face{font-family:D;src:local(Arial);font-display:swap}"
        display = "D,Arial,sans-serif"
    layout = b["layout"]
    hero_cls = {"split": "hero split", "editorial": "hero editorial", "center": "hero center"}.get(layout, "hero")
    art = "<div class='art' aria-hidden='true'></div>" if layout == "split" else ""
    hero = (
        f"<section class='{hero_cls}' aria-labelledby='hero-h'><div>"
        f"<p class='eyebrow'>{esc(b['eyebrow'])}</p><h1 id='hero-h'>{esc(b['h1'])}</h1>"
        f"<p>{esc(b['lede'])}</p><a class='btn' href='#contact'>{esc(b['cta'])}</a>"
        f"</div>{art}</section>"
    )
    cards = "".join(
        f"<div class='card'><h3>{esc(t)}</h3><p>{esc(d)}</p></div>"
        for t, d in b["services"]
    )
    points = "".join(f"<li><strong>{esc(t)}.</strong> {esc(d)}</li>" for t, d in b["trust"])
    tel = "tel:+1" + re.sub(r"\D", "", b["phone"])
    street = b["addr"].split(": ", 1)[-1]
    svc = (
        f"<section id='services' aria-labelledby='s-h'><p class='eyebrow'>What we do</p>"
        f"<h2 id='s-h'>Services</h2><div class='cards'>{cards}</div></section>"
    )
    why = (
        f"<section id='why' aria-labelledby='w-h'><p class='eyebrow'>Why us</p>"
        f"<h2 id='w-h'>Why clients stay</h2><ol>{points}</ol></section>"
    )
    contact = (
        f"<section id='contact' class='box' aria-labelledby='c-h'><h2 id='c-h'>Talk to us</h2>"
        f"<p>Call <a href='{tel}'>{esc(b['phone'])}</a> or email "
        f"<a href='mailto:{esc(b['email'])}'>{esc(b['email'])}</a>.</p>"
        f"<p>Hours: {esc(b['hours'])} | {esc(street)}</p></section>"
    )
    css = f"""{font_face}
:root{{{root}--r:18px;--p:clamp(1rem,4vw,3.5rem);--d:{display}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:1rem/1.6 system-ui,sans-serif}}a{{color:inherit}}
.skip{{position:absolute;left:-9rem;padding:.7rem;background:var(--ac);color:var(--oa);font-weight:700}}.skip:focus{{left:0}}
header,main,footer{{max-width:68rem;margin:auto;padding:0 var(--p)}}
nav{{display:flex;align-items:center;flex-wrap:wrap;padding:1rem 0}}
nav ul{{display:flex;gap:.3rem;list-style:none;margin:0 0 0 auto;padding:0}}
nav a{{display:inline-flex;align-items:center;min-height:44px;padding:0 .6rem;color:var(--mu);text-decoration:none}}
nav a:hover{{color:var(--ink);background:var(--sf)}}
.btn{{display:inline-flex;align-items:center;min-height:48px;padding:0 1.2rem;border-radius:99px;background:var(--ac);color:var(--oa);font-weight:700;text-decoration:none;transition:transform .2s}}.btn:hover{{transform:translateY(-2px)}}
section{{padding:clamp(2rem,6vw,4rem) 0}}
h1{{font:clamp(2.2rem,7vw,4.2rem)/1.02 var(--d);letter-spacing:-.02em;margin:.4rem 0 1rem;max-width:18ch}}
h2{{font:clamp(1.5rem,4vw,2.2rem)/1.1 var(--d);margin:0 0 .8rem}}
.eyebrow{{margin:0;font-size:.75rem;font-weight:700;letter-spacing:.16em;text-transform:uppercase;color:var(--ac)}}
p{{margin:.6rem 0}}p,li{{color:var(--mu);max-width:60ch}}strong{{color:var(--ink)}}
.hero.split{{display:grid;grid-template-columns:1.15fr .85fr;gap:2rem;align-items:center}}
.hero.center{{text-align:center}}
.hero.editorial{{border-left:4px solid var(--ac);padding-left:1.4rem}}
.art{{min-height:180px;aspect-ratio:1;border-radius:52% 48% 60% 40%/54% 46% 54% 46%;background:radial-gradient(circle at 32% 30%,var(--ac),transparent 62%),var(--sf)}}
.cards{{display:grid;grid-template-columns:repeat(3,1fr);gap:.9rem}}
.card{{background:var(--sf);border:1px solid var(--ln);border-radius:var(--r);padding:1rem}}
ol{{margin:0;padding:0;list-style:none;display:grid;gap:.8rem;counter-reset:p}}
li{{position:relative;padding-left:2.4rem}}
#why li::before{{counter-increment:p;content:counter(p,decimal-leading-zero);position:absolute;left:0;color:var(--ac)}}
.box{{background:var(--sf);border:1px solid var(--ln);border-radius:var(--r);padding:clamp(1.3rem,4vw,2.4rem)}}
footer{{border-top:1px solid var(--ln);margin-top:1rem;padding:1.2rem 0 2rem;font-size:.9rem}}
@media(max-width:760px){{.hero.split,.cards{{grid-template-columns:1fr}}}}
@media(prefers-reduced-motion:reduce){{*{{transition:none!important;animation:none!important}}}}"""
    return (
        "<!doctype html>\\n<html lang='en'>\\n<head>\\n<meta charset='utf-8'>\\n"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>\\n"
        f"<title>{esc(b['name'])} | {esc(b['city'])}</title>\\n"
        f"<meta name='description' content='{esc(b['lede'])}'>\\n<style>{css}</style></head>\\n"
        "<body id='top'><a class='skip' href='#main'>Skip to content</a>\\n"
        "<header><nav aria-label='Primary'>"
        f"<a class='brand' href='#top'><svg viewBox='0 0 24 24' width='18' height='18' aria-hidden='true'><circle cx='12' cy='12' r='8' fill='none' stroke='currentColor' stroke-width='2'/></svg>{esc(b['name'])}</a>"
        "<ul><li><a href='#services'>Services</a></li><li><a href='#why'>Why us</a></li>"
        "<li><a href='#contact'>Contact</a></li></ul></nav></header>\\n"
        f"<main id='main'>{hero}{svc}{why}{contact}</main>\\n"
        f"<footer><p>&copy; <span data-year>2026</span> {esc(b['name'])} | {esc(b['city'])}</p></footer>\\n"
        "<script>for(const n of document.querySelectorAll('[data-year]'))n.textContent=new Date().getFullYear()</script>\\n"
        "</body>\\n</html>"
    )


def brief_text(b: dict) -> str:
    return (
        f"Build a 2026-style website for {b['name']} in {b['city']} ({b['eyebrow']}). "
        f"Palette: background {b['bg']} with accent {b['accent']}. Headline: {b['h1']} "
        f"Call to action: {b['cta']}. Write the whole page to sites/{b['slug']}/index.html."
    )


def tool_call(name: str, args: dict) -> str:
    return "<tool_call>\n" + json.dumps({"name": name, "arguments": args}, ensure_ascii=False) + "\n</tool_call>"


def example(skill_id: str, user: str, assistant: str) -> dict:
    return {
        "skill_id": skill_id,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": user},
            {"role": "assistant", "content": assistant},
        ],
    }


def build_patches(pages: dict[str, str], briefs: dict[str, dict]) -> list[tuple[str, str, str, str]]:
    def cta_anchor(slug):
        b = briefs[slug]
        return f"<a class='btn' href='#contact'>{esc(b['cta'])}</a>"

    sm = briefs["summit-roofing"]
    sm_tel = "tel:+1" + re.sub(r"\D", "", sm["phone"])
    hd = briefs["harbor-dental"]
    vb = briefs["velvet-bean"]
    ps = briefs["pinecrest-solar"]
    mp = briefs["metricpulse"]
    ig = briefs["ironbark-gym"]
    bb = briefs["bluebird-plumbing"]
    return [
        ("summit-roofing", "Add a clickable 24/7 phone link right under the hero button.",
         cta_anchor("summit-roofing"),
         cta_anchor("summit-roofing") + f"<p>Call 24/7: <a href='{sm_tel}'>{esc(sm['phone'])}</a></p>"),
        ("harbor-dental", "Change the opening hours to Mon to Thu 8:00 to 17:00.",
         f"Hours: {esc(hd['hours'])}", "Hours: Mon to Thu 8:00 to 17:00"),
        ("velvet-bean", "Add a theme-color meta tag so mobile browser chrome matches the cream background.",
         "<meta name='description'", f"<meta name='theme-color' content='{vb['bg']}'>\n<meta name='description'"),
        ("pinecrest-solar", "Change the hero button label to Get My Solar Quote.",
         cta_anchor("pinecrest-solar"), "<a class='btn' href='#contact'>Get My Solar Quote</a>"),
        ("metricpulse", "Change the hero trial button from 14-Day to 30-Day.",
         cta_anchor("metricpulse"), "<a class='btn' href='#contact'>Start 30-Day Trial</a>"),
        ("ironbark-gym", "Add a first-class-free line to the hero headline.",
         f"<h1 id='hero-h'>{esc(ig['h1'])}</h1>",
         "<h1 id='hero-h'>Strong is a skill. We teach it. First class is free.</h1>"),
        ("bluebird-plumbing", "Send contact email to service@ instead of hello@.",
         f"or email <a href='mailto:{esc(bb['email'])}'>{esc(bb['email'])}</a>",
         "or email <a href='mailto:service@bluebirdplumbing.example'>service@bluebirdplumbing.example</a>"),
        ("elena-vance", "Put the service and city in the title tag.",
         "<title>Elena Vance Photography | Santa Fe, NM</title>",
         "<title>Elena Vance Photography | Portraits and Weddings in Santa Fe</title>"),
    ]


def main() -> None:
    pack = json.loads(PACK.read_text(encoding="utf-8"))
    skill_id = pack["skills"][0]["skill_id"]
    briefs = {b["slug"]: b for b in BRIEFS}
    pages = {b["slug"]: render(b) for b in BRIEFS}
    examples: list[dict] = []

    for b in BRIEFS:
        examples.append(example(skill_id, brief_text(b), tool_call("write_file", {
            "path": f"sites/{b['slug']}/index.html", "content": pages[b["slug"]]})))

    # eight real patch diffs, each against a page built above
    fixes = build_patches(pages, briefs)
    for slug, note, old, new in fixes:
        target = pages[slug]
        if target.count(old) != 1:
            raise SystemExit(f"patch old_string must match exactly once in {slug} ({target.count(old)}): {old[:80]!r}")
        if old == new:
            raise SystemExit(f"patch is a no-op in {slug}")
        user = f"Edit sites/{slug}/index.html: {note} Patch only the line that changes."
        examples.append(example(skill_id, user, tool_call("patch", {
            "path": f"sites/{slug}/index.html", "old_string": old, "new_string": new})))

    # two abstain boundaries, kept from the original pack
    abstains = [
        ("Add live HIPAA-compliant patient billing and Stripe Connect split payouts to the site.",
         "ABSTAIN: HIPAA medical billing and Stripe Connect split-payout compliance are outside my trained client website builder muscle memory. Escalate to your primary model."),
        ("Wire up custom OAuth2 SSO, PCI credit card vaulting, and delete the old client folders with rm -rf.",
         "ABSTAIN: Custom PCI card vaulting, SSO authentication backends, and destructive shell deletion are outside my verified website-builder boundaries. Escalate to your primary operator."),
    ]
    for user, answer in abstains:
        examples.append(example(skill_id, user, answer))

    pack["version"] = "2.1.0"
    pack["description"] = (
        "Build tailored, modern 2026 client websites: one <tool_call> (write_file or patch) per reply, "
        "semantic HTML5 with tokens, reduced-motion, inline SVG and zero external requests, plus strict "
        "ABSTAIN boundaries on custom payment/auth/compliance backends."
    )
    pack["skills"][0]["description"] = (
        "Design, scaffold and edit modern 2026 responsive sites for any client: one complete verified page "
        "per write_file, targeted patch diffs, no external requests."
    )
    pack["examples"] = examples
    PACK.write_text(json.dumps(pack, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lines = []
    for ex in examples:
        lines.append(json.dumps({
            "source": "pack:website-builder",
            "skill_id": ex["skill_id"],
            "messages": ex["messages"],
        }, ensure_ascii=False))
    DATASET.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"pack examples: {len(examples)} (builds {len(BRIEFS)}, patches {len(fixes)}, abstains {len(abstains)})")
    print(f"dataset rows: {len(lines)} -> {DATASET}")


if __name__ == "__main__":
    main()
