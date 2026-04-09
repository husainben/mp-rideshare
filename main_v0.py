from fastapi import FastAPI, Request, Form, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from uuid import uuid4
from datetime import date, datetime, time
import re
from typing import Optional
import os

# -------------------------------------------------
# App + Session Middleware
# -------------------------------------------------

app = FastAPI(title="MP Rideshare")
app.add_middleware(SessionMiddleware, secret_key="supersecretkey123")

# -------------------------------------------------
# Templates - Fix for the caching issue
# -------------------------------------------------

# Create templates directory if it doesn't exist
TEMPLATES_DIR = "templates"
os.makedirs(TEMPLATES_DIR, exist_ok=True)

# Initialize templates with cache disabled
templates = Jinja2Templates(directory=TEMPLATES_DIR)
# Disable template caching to avoid the unhashable dict error
templates.env.cache = None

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
    """Check if email is a valid Melbourne Polytechnic email"""
    staff_pattern = r".*@melbournepolytechnic\.edu\.au$"
    student_pattern = r"^s[0-9]{7}@student\.mp\.edu\.au$"
    return bool(re.match(staff_pattern, email)) or bool(re.match(student_pattern, email))

def get_current_user(request: Request) -> Optional[dict]:
    """Get the current logged-in user from session"""
    email = request.session.get("user_email")
    if email and email in USERS:
        return USERS[email]
    return None

def render_template(request: Request, template_name: str, context: dict = None):
    """Helper function to render templates safely"""
    if context is None:
        context = {}
    # Ensure request is in context
    context["request"] = request
    
    # Force reload template to avoid caching issues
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
    }
    RIDE_OFFERS.append(offer)

    return RedirectResponse(url="/board", status_code=status.HTTP_302_FOUND)

# ---------------- NEED A RIDE ----------------

@app.get("/need", response_class=HTMLResponse)
def need_get(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if not user["has_accepted_terms"]:
        return RedirectResponse(url="/terms", status_code=status.HTTP_302_FOUND)
    
    # Get available offers for the dropdown
    today = date.today()
    available_offers = [o for o in RIDE_OFFERS if o["departure_date"] >= today and o["seats_available"] > 0]
    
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
                              {"user": user, "error": "Selected offer not found."})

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

    return RedirectResponse(url="/board", status_code=status.HTTP_302_FOUND)

# ---------------- BOARD ----------------

@app.get("/board", response_class=HTMLResponse)
def board(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if not user["has_accepted_terms"]:
        return RedirectResponse(url="/terms", status_code=status.HTTP_302_FOUND)

    today = date.today()
    active_offers = [o for o in RIDE_OFFERS if o["departure_date"] >= today]

    total_offers = len(active_offers)
    ev_offers = len([o for o in active_offers if o["car_type"] == "ev"])

    return render_template(request, "board.html", {
        "user": user,
        "offers": active_offers,
        "total_offers": total_offers,
        "ev_offers": ev_offers,
    })

# Create sample HTML templates if they don't exist
def create_sample_templates():
    """Create sample HTML templates if they don't exist"""
    template_contents = {
        "home.html": """<!DOCTYPE html>
<html>
<head><title>MP Rideshare - Home</title></head>
<body>
    <h1>Welcome to MP Rideshare</h1>
    {% if user %}
        <p>Welcome back, {{ user.email }}!</p>
        <a href="/board">View Ride Board</a> | <a href="/logout">Logout</a>
    {% else %}
        <a href="/login">Login</a>
    {% endif %}
</body>
</html>""",
        
        "login.html": """<!DOCTYPE html>
<html>
<head><title>MP Rideshare - Login</title></head>
<body>
    <h1>Login</h1>
    {% if error %}
        <p style="color: red;">{{ error }}</p>
    {% endif %}
    <form method="post">
        <label>Email: <input type="email" name="email" required></label><br>
        <button type="submit">Login</button>
    </form>
</body>
</html>""",
        
        "terms.html": """<!DOCTYPE html>
<html>
<head><title>MP Rideshare - Terms</title></head>
<body>
    <h1>Terms and Conditions (Version {{ version }})</h1>
    {% if error %}
        <p style="color: red;">{{ error }}</p>
    {% endif %}
    <p>Please read and accept the terms and conditions.</p>
    <form method="post">
        <label>
            <input type="checkbox" name="accept" value="yes" required>
            I accept the Terms and Conditions
        </label>
        <br><br>
        <button type="submit">Accept</button>
    </form>
</body>
</html>""",
        
        "offer_ride.html": """<!DOCTYPE html>
<html>
<head><title>MP Rideshare - Offer a Ride</title></head>
<body>
    <h1>Offer a Ride</h1>
    {% if error %}
        <p style="color: red;">{{ error }}</p>
    {% endif %}
    <form method="post">
        <label>From: <input type="text" name="from_location" required></label><br>
        <label>Departure Date: <input type="date" name="departure_date" required></label><br>
        <label>Departure Time: <input type="time" name="departure_time" required></label><br>
        <label>Return Time: <input type="time" name="return_time"></label><br>
        <label>Seats Available: <input type="number" name="seats_available" min="1" required></label><br>
        <label>Cost per Student: $<input type="number" step="0.01" name="cost_per_student" required></label><br>
        <label>Car Type: 
            <select name="car_type">
                <option value="petrol">Petrol</option>
                <option value="ev">Electric (EV)</option>
            </select>
        </label><br>
        <button type="submit">Post Offer</button>
    </form>
    <a href="/board">Cancel</a>
</body>
</html>""",
        
        "need_ride.html": """<!DOCTYPE html>
<html>
<head><title>MP Rideshare - Need a Ride</title></head>
<body>
    <h1>Request a Ride</h1>
    {% if error %}
        <p style="color: red;">{{ error }}</p>
    {% endif %}
    <form method="post">
        <label>Offer ID: <input type="text" name="offer_id" required></label><br>
        <label>Pickup Location: <input type="text" name="pickup_location" required></label><br>
        <label>Pickup Latitude: <input type="number" step="any" name="pickup_lat" required></label><br>
        <label>Pickup Longitude: <input type="number" step="any" name="pickup_lng" required></label><br>
        <button type="submit">Request Ride</button>
    </form>
    <a href="/board">Cancel</a>
</body>
</html>""",
        
        "board.html": """<!DOCTYPE html>
<html>
<head><title>MP Rideshare - Ride Board</title></head>
<body>
    <h1>Ride Board</h1>
    <p>Welcome, {{ user.email }}!</p>
    <p>Total Offers: {{ total_offers }} | EV Offers: {{ ev_offers }}</p>
    
    <h2>Available Rides</h2>
    {% if offers %}
        <ul>
        {% for offer in offers %}
            <li>
                <strong>From:</strong> {{ offer.from_location }}<br>
                <strong>To:</strong> {{ offer.to_location }}<br>
                <strong>Departure:</strong> {{ offer.departure_date }} at {{ offer.departure_time }}<br>
                <strong>Seats:</strong> {{ offer.seats_available }}<br>
                <strong>Cost:</strong> ${{ offer.cost_per_student }}<br>
                <strong>Car Type:</strong> {{ offer.car_type }}
                {% if offer.return_time %}
                    <br><strong>Return time:</strong> {{ offer.return_time }}
                {% endif %}
                <br><br>
            </li>
        {% endfor %}
        </ul>
    {% else %}
        <p>No active rides available.</p>
    {% endif %}
    
    <p>
        <a href="/offer">Offer a Ride</a> |
        <a href="/need">Need a Ride</a> |
        <a href="/logout">Logout</a>
    </p>
</body>
</html>"""
    }
    
    for filename, content in template_contents.items():
        filepath = os.path.join(TEMPLATES_DIR, filename)
        if not os.path.exists(filepath):
            with open(filepath, 'w', encoding='utf-8') as f:
                f.write(content)
            print(f"✓ Created template: {filepath}")
        else:
            print(f"✓ Template already exists: {filepath}")

# Create templates when the app starts
print("Checking templates...")
create_sample_templates()
print("Application ready!")