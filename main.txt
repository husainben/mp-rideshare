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
        "status": "active"  # NEW: Track offer status
    }
    RIDE_OFFERS.append(offer)

    return RedirectResponse(url="/board", status_code=status.HTTP_302_FOUND)

# ---------------- CANCEL OFFER ----------------

@app.post("/cancel_offer/{offer_id}")
def cancel_offer(request: Request, offer_id: str):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    
    # Find the offer
    offer = next((o for o in RIDE_OFFERS if o["offer_id"] == offer_id), None)
    if not offer:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)
    
    # Check if user is the driver
    if offer["driver_email"] != user["email"]:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)
    
    # Remove the offer
    RIDE_OFFERS.remove(offer)
    
    # Also cancel any pending requests for this offer
    global RIDE_REQUESTS
    RIDE_REQUESTS = [r for r in RIDE_REQUESTS if r["offer_id"] != offer_id]
    
    return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

# ---------------- CANCEL REQUEST ----------------

@app.post("/cancel_request/{request_id}")
def cancel_request(request: Request, request_id: str):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    
    # Find the request
    ride_request = next((r for r in RIDE_REQUESTS if r["request_id"] == request_id), None)
    if not ride_request:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)
    
    # Check if user is the rider
    if ride_request["rider_email"] != user["email"]:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)
    
    # Remove the request
    RIDE_REQUESTS.remove(ride_request)
    
    return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

# ---------------- UPDATE REQUEST STATUS ----------------

@app.post("/update_request_status/{request_id}")
def update_request_status(request: Request, request_id: str, status_action: str = Form(...)):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    
    # Find the request
    ride_request = next((r for r in RIDE_REQUESTS if r["request_id"] == request_id), None)
    if not ride_request:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)
    
    # Find the associated offer
    offer = next((o for o in RIDE_OFFERS if o["offer_id"] == ride_request["offer_id"]), None)
    if not offer:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)
    
    # Check if user is the driver
    if offer["driver_email"] != user["email"]:
        return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)
    
    # Update status
    if status_action in ["accepted", "completed", "cancelled"]:
        ride_request["status"] = status_action
        
        # If accepted, reduce available seats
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
    
    # Get available offers for the dropdown
    today = date.today()
    available_offers = [o for o in RIDE_OFFERS if o["departure_date"] >= today and o["seats_available"] > 0 and o["status"] == "active"]
    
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
    
    # Check if user already requested this ride
    existing_request = next((r for r in RIDE_REQUESTS if r["offer_id"] == offer_id and r["rider_email"] == user["email"]), None)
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
        "status": "pending",  # pending, accepted, completed, cancelled
        "created_at": datetime.utcnow(),
    }
    RIDE_REQUESTS.append(ride_request)

    return RedirectResponse(url="/my_rides", status_code=status.HTTP_302_FOUND)

# ---------------- MY RIDES (NEW FEATURE) ----------------

@app.get("/my_rides", response_class=HTMLResponse)
def my_rides(request: Request):
    user = get_current_user(request)
    if not user:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    if not user["has_accepted_terms"]:
        return RedirectResponse(url="/terms", status_code=status.HTTP_302_FOUND)
    
    # Get user's ride offers
    my_offers = [o for o in RIDE_OFFERS if o["driver_email"] == user["email"]]
    
    # Get user's ride requests
    my_requests = []
    for req in RIDE_REQUESTS:
        if req["rider_email"] == user["email"]:
            # Find the associated offer details
            offer = next((o for o in RIDE_OFFERS if o["offer_id"] == req["offer_id"]), None)
            my_requests.append({
                "request": req,
                "offer": offer
            })
    
    # Get requests received for user's offers (as a driver)
    received_requests = []
    for offer in my_offers:
        for req in RIDE_REQUESTS:
            if req["offer_id"] == offer["offer_id"]:
                # Find rider details
                rider = USERS.get(req["rider_email"], {})
                received_requests.append({
                    "request": req,
                    "offer": offer,
                    "rider": rider
                })
    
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
    active_offers = [o for o in RIDE_OFFERS if o["departure_date"] >= today and o["seats_available"] > 0 and o["status"] == "active"]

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
<head><title>MP Rideshare - Home</title>
<style>
    body { font-family: Arial, sans-serif; max-width: 800px; margin: 0 auto; padding: 20px; text-align: center; }
    .button { display: inline-block; padding: 10px 20px; margin: 10px; background-color: #4CAF50; color: white; text-decoration: none; border-radius: 5px; }
    .button:hover { background-color: #45a049; }
</style>
</head>
<body>
    <h1>Welcome to MP Rideshare</h1>
    <p>Carpooling for Melbourne Polytechnic students and staff</p>
    {% if user %}
        <p>Welcome back, {{ user.email }}!</p>
        <a href="/board" class="button">View Ride Board</a>
        <a href="/my_rides" class="button">My Rides</a>
        <a href="/logout" class="button">Logout</a>
    {% else %}
        <a href="/login" class="button">Login</a>
    {% endif %}
</body>
</html>""",
        
        "login.html": """<!DOCTYPE html>
<html>
<head><title>MP Rideshare - Login</title>
<style>
    body { font-family: Arial, sans-serif; max-width: 400px; margin: 0 auto; padding: 20px; }
    .error { color: red; margin-bottom: 15px; }
    input, button { width: 100%; padding: 10px; margin: 10px 0; }
</style>
</head>
<body>
    <h1>Login</h1>
    {% if error %}
        <div class="error">{{ error }}</div>
    {% endif %}
    <form method="post">
        <label>Email:</label>
        <input type="email" name="email" required placeholder="s1234567@student.mp.edu.au">
        <button type="submit">Login</button>
    </form>
</body>
</html>""",
        
        "terms.html": """<!DOCTYPE html>
<html>
<head><title>MP Rideshare - Terms</title>
<style>
    body { font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px; }
    .error { color: red; margin-bottom: 15px; }
    .terms-box { border: 1px solid #ddd; padding: 15px; margin: 15px 0; height: 300px; overflow-y: scroll; }
</style>
</head>
<body>
    <h1>Terms and Conditions (Version {{ version }})</h1>
    {% if error %}
        <div class="error">{{ error }}</div>
    {% endif %}
    <div class="terms-box">
        <h3>MP Rideshare Terms of Service</h3>
        <p>By using MP Rideshare, you agree to:</p>
        <ul>
            <li>Provide accurate information about yourself and your rides</li>
            <li>Be respectful to other users</li>
            <li>Not use the service for commercial purposes</li>
            <li>MP Rideshare is not responsible for any accidents or incidents</li>
            <li>Users ride at their own risk</li>
            <li>Drivers must have a valid driver's license and insurance</li>
        </ul>
    </div>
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
<head><title>MP Rideshare - Offer a Ride</title>
<style>
    body { font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px; }
    .form-group { margin-bottom: 15px; }
    label { display: block; margin-bottom: 5px; font-weight: bold; }
    input, select { width: 100%; padding: 8px; border: 1px solid #ddd; border-radius: 4px; }
    button { background-color: #4CAF50; color: white; padding: 10px 15px; border: none; border-radius: 4px; cursor: pointer; }
    .error { color: red; margin-bottom: 15px; }
</style>
</head>
<body>
    <h1>Offer a Ride</h1>
    {% if error %}
        <div class="error">{{ error }}</div>
    {% endif %}
    <form method="post">
        <div class="form-group">
            <label>From Location:</label>
            <input type="text" name="from_location" required placeholder="e.g., Melbourne CBD">
        </div>
        <div class="form-group">
            <label>Departure Date:</label>
            <input type="date" name="departure_date" required>
        </div>
        <div class="form-group">
            <label>Departure Time:</label>
            <input type="time" name="departure_time" required>
        </div>
        <div class="form-group">
            <label>Return Time (Optional):</label>
            <input type="time" name="return_time">
        </div>
        <div class="form-group">
            <label>Seats Available:</label>
            <input type="number" name="seats_available" min="1" max="8" required>
        </div>
        <div class="form-group">
            <label>Cost per Student ($):</label>
            <input type="number" step="0.01" name="cost_per_student" required>
        </div>
        <div class="form-group">
            <label>Car Type:</label>
            <select name="car_type">
                <option value="petrol">Petrol</option>
                <option value="ev">Electric (EV)</option>
            </select>
        </div>
        <button type="submit">Post Offer</button>
        <a href="/board" style="margin-left: 10px;">Cancel</a>
    </form>
</body>
</html>""",
        
        "need_ride.html": """<!DOCTYPE html>
<html>
<head>
    <title>MP Rideshare - Need a Ride</title>
    <style>
        body { font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px; }
        .form-group { margin-bottom: 15px; }
        label { display: block; margin-bottom: 5px; font-weight: bold; }
        input, select { width: 100%; padding: 8px; border: 1px solid #ddd; border-radius: 4px; }
        button { background-color: #4CAF50; color: white; padding: 10px 15px; border: none; border-radius: 4px; cursor: pointer; }
        .error { color: red; margin-bottom: 15px; }
        .info { background-color: #e7f3ff; padding: 10px; border-radius: 4px; margin-bottom: 20px; }
    </style>
</head>
<body>
    <h1>Request a Ride</h1>
    
    {% if error %}
        <div class="error">{{ error }}</div>
    {% endif %}
    
    <div class="info">
        <strong>💡 Tip:</strong> Select a ride and enter your pickup location.
    </div>
    
    <form method="post">
        <div class="form-group">
            <label>Select Ride:</label>
            <select name="offer_id" required>
                <option value="">-- Select a ride --</option>
                {% for offer in offers %}
                <option value="{{ offer.offer_id }}">
                    {{ offer.from_location }} to {{ offer.to_location }} - 
                    {{ offer.departure_date }} at {{ offer.departure_time }} - 
                    {{ offer.seats_available }} seats - ${{ offer.cost_per_student }}
                </option>
                {% endfor %}
            </select>
        </div>
        
        <div class="form-group">
            <label>Pickup Location:</label>
            <input type="text" name="pickup_location" placeholder="Enter your pickup address" required>
        </div>
        
        <div class="form-group">
            <label>Latitude:</label>
            <input type="number" step="any" name="pickup_lat" placeholder="-37.8136" required>
        </div>
        
        <div class="form-group">
            <label>Longitude:</label>
            <input type="number" step="any" name="pickup_lng" placeholder="144.9631" required>
        </div>
        
        <button type="submit">Request Ride</button>
        <a href="/board" style="margin-left: 10px;">Cancel</a>
    </form>
</body>
</html>""",
        
        "board.html": """<!DOCTYPE html>
<html>
<head>
    <title>MP Rideshare - Ride Board</title>
    <style>
        body { font-family: Arial, sans-serif; max-width: 1000px; margin: 0 auto; padding: 20px; }
        .nav { margin-bottom: 20px; }
        .nav a { margin-right: 15px; text-decoration: none; }
        .stats { background-color: #f0f0f0; padding: 15px; border-radius: 5px; margin-bottom: 20px; }
        .offer-card { border: 1px solid #ddd; border-radius: 5px; padding: 15px; margin-bottom: 15px; }
        .offer-card h3 { margin-top: 0; }
        .badge { display: inline-block; padding: 3px 8px; border-radius: 3px; font-size: 12px; }
        .badge-ev { background-color: #4CAF50; color: white; }
        .badge-petrol { background-color: #ff9800; color: white; }
    </style>
</head>
<body>
    <div class="nav">
        <a href="/">Home</a>
        <a href="/board">Ride Board</a>
        <a href="/offer">Offer a Ride</a>
        <a href="/need">Need a Ride</a>
        <a href="/my_rides">My Rides</a>
        <a href="/logout">Logout</a>
    </div>
    
    <h1>Ride Board</h1>
    <p>Welcome, {{ user.email }}!</p>
    
    <div class="stats">
        <strong>Statistics:</strong><br>
        Total Active Offers: {{ total_offers }}<br>
        EV Offers: {{ ev_offers }}
    </div>
    
    <h2>Available Rides</h2>
    {% if offers %}
        {% for offer in offers %}
        <div class="offer-card">
            <h3>{{ offer.from_location }} → {{ offer.to_location }}</h3>
            <p>
                <strong>Departure:</strong> {{ offer.departure_date }} at {{ offer.departure_time }}<br>
                <strong>Seats:</strong> {{ offer.seats_available }}<br>
                <strong>Cost:</strong> ${{ offer.cost_per_student }}<br>
                <strong>Car Type:</strong> 
                <span class="badge {% if offer.car_type == 'ev' %}badge-ev{% else %}badge-petrol{% endif %}">
                    {{ offer.car_type.upper() }}
                </span>
                {% if offer.return_time %}
                    <br><strong>Return Time:</strong> {{ offer.return_time }}
                {% endif %}
            </p>
        </div>
        {% endfor %}
    {% else %}
        <p>No active rides available. <a href="/offer">Offer a ride</a> to get started!</p>
    {% endif %}
</body>
</html>""",
        
        "my_rides.html": """<!DOCTYPE html>
<html>
<head>
    <title>MP Rideshare - My Rides</title>
    <style>
        body { font-family: Arial, sans-serif; max-width: 1200px; margin: 0 auto; padding: 20px; }
        .nav { margin-bottom: 20px; }
        .nav a { margin-right: 15px; text-decoration: none; }
        .section { margin-bottom: 30px; }
        .card { border: 1px solid #ddd; border-radius: 5px; padding: 15px; margin-bottom: 15px; }
        .status { display: inline-block; padding: 3px 8px; border-radius: 3px; font-size: 12px; font-weight: bold; }
        .status-pending { background-color: #ffc107; color: #000; }
        .status-accepted { background-color: #4CAF50; color: white; }
        .status-completed { background-color: #2196F3; color: white; }
        .status-cancelled { background-color: #f44336; color: white; }
        button { background-color: #f44336; color: white; padding: 5px 10px; border: none; border-radius: 3px; cursor: pointer; }
        button.accept { background-color: #4CAF50; }
        button.complete { background-color: #2196F3; }
        .button-small { font-size: 12px; padding: 3px 8px; margin-left: 10px; }
    </style>
</head>
<body>
    <div class="nav">
        <a href="/">Home</a>
        <a href="/board">Ride Board</a>
        <a href="/offer">Offer a Ride</a>
        <a href="/need">Need a Ride</a>
        <a href="/my_rides">My Rides</a>
        <a href="/logout">Logout</a>
    </div>
    
    <h1>My Rides</h1>
    <p>Welcome, {{ user.email }}!</p>
    
    <!-- My Ride Offers -->
    <div class="section">
        <h2>My Ride Offers (as Driver)</h2>
        {% if my_offers %}
            {% for offer in my_offers %}
            <div class="card">
                <h3>{{ offer.from_location }} → {{ offer.to_location }}</h3>
                <p>
                    <strong>Departure:</strong> {{ offer.departure_date }} at {{ offer.departure_time }}<br>
                    <strong>Seats Available:</strong> {{ offer.seats_available }}<br>
                    <strong>Cost:</strong> ${{ offer.cost_per_student }}<br>
                    <strong>Car Type:</strong> {{ offer.car_type.upper() }}
                </p>
                <form method="post" action="/cancel_offer/{{ offer.offer_id }}" style="display: inline;">
                    <button type="submit" onclick="return confirm('Are you sure you want to cancel this ride offer?')">Cancel Offer</button>
                </form>
            </div>
            {% endfor %}
        {% else %}
            <p>You haven't offered any rides yet. <a href="/offer">Offer a ride</a></p>
        {% endif %}
    </div>
    
    <!-- Received Requests (as Driver) -->
    <div class="section">
        <h2>Requests Received (as Driver)</h2>
        {% if received_requests %}
            {% for item in received_requests %}
            <div class="card">
                <h3>Request from {{ item.rider.email if item.rider else item.request.rider_email }}</h3>
                <p>
                    <strong>Pickup Location:</strong> {{ item.request.pickup_location }}<br>
                    <strong>Coordinates:</strong> ({{ item.request.pickup_lat }}, {{ item.request.pickup_lng }})<br>
                    <strong>Status:</strong> 
                    <span class="status status-{{ item.request.status }}">
                        {{ item.request.status.upper() }}
                    </span><br>
                    <strong>Ride:</strong> {{ item.offer.from_location }} → {{ item.offer.to_location }} on {{ item.offer.departure_date }}
                </p>
                
                {% if item.request.status == 'pending' %}
                <form method="post" action="/update_request_status/{{ item.request.request_id }}" style="display: inline;">
                    <input type="hidden" name="status_action" value="accepted">
                    <button type="submit" class="accept">Accept Request</button>
                </form>
                <form method="post" action="/update_request_status/{{ item.request.request_id }}" style="display: inline;">
                    <input type="hidden" name="status_action" value="cancelled">
                    <button type="submit" onclick="return confirm('Cancel this request?')">Reject</button>
                </form>
                {% elif item.request.status == 'accepted' %}
                <form method="post" action="/update_request_status/{{ item.request.request_id }}" style="display: inline;">
                    <input type="hidden" name="status_action" value="completed">
                    <button type="submit" class="complete">Mark as Completed</button>
                </form>
                {% endif %}
            </div>
            {% endfor %}
        {% else %}
            <p>No ride requests received yet.</p>
        {% endif %}
    </div>
    
    <!-- My Ride Requests (as Rider) -->
    <div class="section">
        <h2>My Ride Requests (as Rider)</h2>
        {% if my_requests %}
            {% for item in my_requests %}
            <div class="card">
                <h3>Request to {{ item.offer.from_location if item.offer else 'Unknown' }}</h3>
                <p>
                    <strong>Pickup Location:</strong> {{ item.request.pickup_location }}<br>
                    <strong>Status:</strong> 
                    <span class="status status-{{ item.request.status }}">
                        {{ item.request.status.upper() }}
                    </span><br>
                    {% if item.offer %}
                    <strong>Ride Details:</strong> Departure {{ item.offer.departure_date }} at {{ item.offer.departure_time }}<br>
                    <strong>Driver:</strong> {{ item.offer.driver_email }}<br>
                    <strong>Cost:</strong> ${{ item.offer.cost_per_student }}
                    {% endif %}
                </p>
                
                {% if item.request.status == 'pending' %}
                <form method="post" action="/cancel_request/{{ item.request.request_id }}" style="display: inline;">
                    <button type="submit" onclick="return confirm('Cancel this ride request?')">Cancel Request</button>
                </form>
                {% endif %}
            </div>
            {% endfor %}
        {% else %}
            <p>You haven't requested any rides yet. <a href="/need">Request a ride</a></p>
        {% endif %}
    </div>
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