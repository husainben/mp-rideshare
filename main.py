from fastapi import FastAPI, Request, Form, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from uuid import uuid4
from datetime import date, datetime, time
import re
from typing import Optional
import os
from fastapi.staticfiles import StaticFiles

# -------------------------------------------------
# App + Session Middleware
# -------------------------------------------------

app = FastAPI(title="MP Rideshare")
app.add_middleware(SessionMiddleware, secret_key="supersecretkey123")

app.mount("/static", StaticFiles(directory="static"), name="static")

# -------------------------------------------------
# Templates - Fix for the caching issue
# -------------------------------------------------

TEMPLATES_DIR = "templates"
os.makedirs(TEMPLATES_DIR, exist_ok=True)

templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.cache = None  # Disable caching

# -------------------------------------------------
# In-memory "database"
# -------------------------------------------------

USERS = {}
RIDE_OFFERS = []
RIDE_REQUESTS = []
TERMS_VERSION = "1.0"

# -------------------------------------------------
# Helper Functions
# -------------------------------------------------

def is_mp_email(email: str) -> bool:
    staff_pattern = r".*@melbournepolytechnic\.edu\.au$"
    student_pattern = r"^s[0-9]{7}@student\.mp\.edu\.au$"
    return bool(re.match(staff_pattern, email)) or bool(re.match(student_pattern, email))

def get_current_user(request: Request) -> Optional[dict]:
    email = request.session.get("user_email")
    if email and email in USERS:
        return USERS[email]
    return None

def render_template(request: Request, template_name: str, context: dict = None):
    if context is None:
        context = {}
    context["request"] = request
    template = templates.env.get_template(template_name)
    content = template.render(context)
    return HTMLResponse(content=content)

# -------------------------------------------------
# Routes
# -------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    user = get_current_user(request)
    return render_template(request, "home.html", {"user": user})

# ---------------- LOGIN ----------------

@app.get("/login", response_class=HTMLResponse)
def login_get(request: Request):
    return render_template(request, "login.html", {"error": None})

@app.post("/login", response_class=HTMLResponse)
def login_post(request: Request, email: str = Form(...)):
    email = email.strip().lower()

    if not is_mp_email(email):
        return render_template(request, "login.html",
                              {"error": "Please use a valid Melbourne Polytechnic email."})

    if email not in USERS:
        USERS[email] = {
            "email": email,
            "has_accepted_terms": False,
            "created_at": datetime.utcnow(),
        }

    request.session["user_email"] = email

    if not USERS[email]["has_accepted_terms"]:
        return RedirectResponse(url="/terms", status_code=status.HTTP_302_FOUND)

    return RedirectResponse(url="/board", status_code=status.HTTP_302_FOUND)

# ---------------- LOGOUT ----------------

@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)

# ---------------- TERMS ----------------

@app.get("/terms", response_class=HTMLResponse)
def terms_get(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)

    return render_template(request, "terms.html",
                          {"user": user, "version": TERMS_VERSION})

@app.post("/terms", response_class=HTMLResponse)
def terms_post(request: Request, accept: Optional[str] = Form(None)):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)

    if accept != "yes":
        return render_template(request, "terms.html", {
            "user": user,
            "version": TERMS_VERSION,
            "error": "You must accept the Terms & Conditions to use MP Rideshare.",
        })

    user["has_accepted_terms"] = True
    return RedirectResponse(url="/board", status_code=status.HTTP_302_FOUND)

# ---------------- OFFER A RIDE ----------------

@app.get("/offer", response_class=HTMLResponse)
def offer_get(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if not user["has_accepted_terms"]:
        return RedirectResponse(url="/terms", status_code=status.HTTP_302_FOUND)

    return render_template(request, "offer_ride.html", {"user": user, "error": None})

@app.post("/offer", response_class=HTMLResponse)
def offer_post(
    request: Request,
    from_location: str = Form(...),
    departure_date: str = Form(...),
    departure_time: str = Form(...),
    return_time: str = Form(""),
    seats_available: int = Form(...),
    cost_per_student: float = Form(...),
    car_type: str = Form(...),
):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if not user["has_accepted_terms"]:
        return RedirectResponse(url="/terms", status_code=status.HTTP_302_FOUND)

    if car_type not in ["petrol", "ev"]:
        return render_template(request, "offer_ride.html",
                              {"user": user, "error": "Car type must be petrol or ev."})

    try:
        dep_date = date.fromisoformat(departure_date)
        dep_time = time.fromisoformat(departure_time)
        ret_time = time.fromisoformat(return_time) if return_time else None
    except ValueError:
        return render_template(request, "offer_ride.html",
                              {"user": user, "error": "Invalid date or time format."})

    offer = {
        "offer_id": str(uuid4()),
        "driver_email": user["email"],
        "from_location": from_location,
        "to_location": "Melbourne Polytechnic",
        "departure_date": dep_date,
        "departure_time": dep_time,
        "return_time": ret_time,
        "seats_available": seats_available,
        "cost_per_student": cost_per_student,
        "car_type": car_type,
        "created_at": datetime.utcnow(),
        "status": "active"
    }
    RIDE_OFFERS.append(offer)

    return RedirectResponse(url="/board", status_code=status.HTTP_302_FOUND)

# ---------------- CANCEL OFFER ----------------

@app.post("/cancel_offer/{offer_id}")
def cancel_offer(request: Request, offer_id: str):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)

    offer = next((o for o in RIDE_OFFERS if o["offer_id"] == offer_id), None)
    if not offer:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

    if offer["driver_email"] != user["email"]:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

    RIDE_OFFERS.remove(offer)

    global RIDE_REQUESTS
    RIDE_REQUESTS = [r for r in RIDE_REQUESTS if r["offer_id"] != offer_id]

    return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

# ---------------- CANCEL REQUEST ----------------

@app.post("/cancel_request/{request_id}")
def cancel_request(request: Request, request_id: str):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)

    ride_request = next((r for r in RIDE_REQUESTS if r["request_id"] == request_id), None)
    if not ride_request:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

    if ride_request["rider_email"] != user["email"]:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

    RIDE_REQUESTS.remove(ride_request)

    return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

# ---------------- UPDATE REQUEST STATUS ----------------

@app.post("/update_request_status/{request_id}")
def update_request_status(request: Request, request_id: str, status_action: str = Form(...)):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)

    ride_request = next((r for r in RIDE_REQUESTS if r["request_id"] == request_id), None)
    if not ride_request:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

    offer = next((o for o in RIDE_OFFERS if o["offer_id"] == ride_request["offer_id"]), None)
    if not offer:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

    if offer["driver_email"] != user["email"]:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

    if status_action in ["accepted", "completed", "cancelled"]:
        ride_request["status"] = status_action

        if status_action == "accepted":
            offer["seats_available"] -= 1

    return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

# ---------------- NEED A RIDE ----------------

@app.get("/need", response_class=HTMLResponse)
def need_get(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if not user["has_accepted_terms"]:
        return RedirectResponse(url="/terms", status_code=status.HTTP_302_FOUND)

    today = date.today()
    available_offers = [
        o for o in RIDE_OFFERS
        if o["departure_date"] >= today and o["seats_available"] > 0 and o["status"] == "active"
    ]

    return render_template(request, "need_ride.html",
                          {"user": user, "error": None, "offers": available_offers})

@app.post("/need", response_class=HTMLResponse)
def need_post(
    request: Request,
    offer_id: str = Form(...),
    pickup_location: str = Form(...),
    pickup_lat: float = Form(...),
    pickup_lng: float = Form(...),
):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if not user["has_accepted_terms"]:
        return RedirectResponse(url="/terms", status_code=status.HTTP_302_FOUND)

    offer = next((o for o in RIDE_OFFERS if o["offer_id"] == offer_id), None)
    if not offer:
        return render_template(request, "need_ride.html",
                              {"user": user, "error": "Selected offer not found.", "offers": RIDE_OFFERS})

    existing_request = next(
        (r for r in RIDE_REQUESTS if r["offer_id"] == offer_id and r["rider_email"] == user["email"]),
        None
    )
    if existing_request:
        return render_template(request, "need_ride.html",
                              {"user": user, "error": "You have already requested this ride.", "offers": RIDE_OFFERS})

    ride_request = {
        "request_id": str(uuid4()),
        "offer_id": offer_id,
        "rider_email": user["email"],
        "pickup_location": pickup_location,
        "pickup_lat": pickup_lat,
        "pickup_lng": pickup_lng,
        "status": "pending",
        "created_at": datetime.utcnow(),
    }
    RIDE_REQUESTS.append(ride_request)

    return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

# ---------------- MY RIDES ----------------

@app.get("/my_rides", response_class=HTMLResponse)
def my_rides(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if not user["has_accepted_terms"]:
        return RedirectResponse(url="/terms", status_code=status.HTTP_302_FOUND)

    my_offers = [o for o in RIDE_OFFERS if o["driver_email"] == user["email"]]

    my_requests = []
    for req in RIDE_REQUESTS:
        if req["rider_email"] == user["email"]:
            offer = next((o for o in RIDE_OFFERS if o["offer_id"] == req["offer_id"]), None)
            my_requests.append({"request": req, "offer": offer})

    received_requests = []
    for offer in my_offers:
        for req in RIDE_REQUESTS:
            if req["offer_id"] == offer["offer_id"]:
                rider = USERS.get(req["rider_email"], {})
                received_requests.append({"request": req, "offer": offer, "rider": rider})

    return render_template(request, "my_rides.html", {
        "user": user,
        "my_offers": my_offers,
        "my_requests": my_requests,
        "received_requests": received_requests
    })

# ---------------- BOARD ----------------

@app.get("/board", response_class=HTMLResponse)
def board(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if not user["has_accepted_terms"]:
        return RedirectResponse(url="/terms", status_code=status.HTTP_302_FOUND)

    today = date.today()
    active_offers = [
        o for o in RIDE_OFFERS
        if o["departure_date"] >= today and o["seats_available"] > 0 and o["status"] == "active"
    ]

    total_offers = len(active_offers)
    ev_offers = len([o for o in active_offers if o["car_type"] == "ev"])

    return render_template(request, "board.html", {
        "user": user,
        "offers": active_offers,
        "total_offers": total_offers,
        "ev_offers": ev_offers,
    })

# -------------------------------------------------
# Local Development Entrypoint (Not used by Render)
# -------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
