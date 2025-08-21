from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
from werkzeug.utils import secure_filename
from flask_socketio import SocketIO, emit, join_room
from supabase import create_client
from config import SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY
from datetime import datetime
import os, hashlib, uuid
from time import time
from flask_mail import Mail, Message
from authlib.integrations.flask_client import OAuth
from openai import OpenAI
from dotenv import load_dotenv

# ✅ Import blueprints
from admin_routes import admin_bp
from auth import auth_bp, oauth  # import oauth from auth.py, so it's same instance

# ------------------ INITIAL SETUP ------------------

# ✅ Load environment variables first
load_dotenv()

# ✅ Create Flask app
app = Flask(
    __name__,
    template_folder=os.path.abspath(os.path.join(os.path.dirname(__file__), '../templates')),
    static_folder=os.path.abspath(os.path.join(os.path.dirname(__file__), '../static'))
)

# ✅ Secret key for sessions
app.secret_key = os.getenv('SECRET_KEY', 'supersecretkey_change_this')

# ✅ Initialize SocketIO
socketio = SocketIO(app)

# ✅ Initialize Supabase client
supabase = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)

# ✅ Register blueprints with correct prefixes
app.register_blueprint(auth_bp, url_prefix='/auth')    # ✅ Fixed: Added /auth prefix
app.register_blueprint(admin_bp, url_prefix='/admin')

# ✅ Initialize OAuth (shared instance from auth.py)
oauth.init_app(app)

# ✅ Initialize OpenAI client
client = OpenAI(api_key=os.getenv('OPENAI_API_KEY'))

# (Optional: add other routes or features below)


@app.route('/helper-question', methods=['POST'])
def helper_question():
    user_q = request.form.get('question', '').strip()
    print("🔍 User question:", user_q)
    
    # 1️⃣ Try Supabase FAQ
    faq_res = supabase.table("faq").select("*").execute().data or []
    answer = None
    for row in faq_res:
        if row['question'].lower() in user_q.lower() or (
            row.get('keywords') and any(k.strip().lower() in user_q.lower() for k in row['keywords'].split(','))
        ):
            answer = row['answer']
            print("✅ Answer from FAQ:", answer)
            break
    
    # 2️⃣ If no answer, call OpenAI
    if not answer:
        completion = client.chat.completions.create(
            model="gpt-4o",
            messages=[
                {"role": "system", "content": "You are RoomieJoin assistant. Answer short, polite, mix Urdu & English."},
                {"role": "user", "content": user_q}
            ]
        )
        answer = completion.choices[0].message.content
        print("🤖 Answer from OpenAI:", answer)
    
    return jsonify({"answer": answer})

# ------------------ HOME ------------------
@app.route('/')
def home():
    return render_template('home.html')

@app.route('/terms')
def terms():
    return render_template('auth/terms.html')

@app.route('/privacy')
def privacy():
    return render_template('auth/privacy.html')

@app.route('/faq')
def faq():
    return render_template('auth/faq.html')

         # 🔁 Gmail App Password (not real password)

# Mail config
app.config['MAIL_SERVER'] = 'smtp.hostinger.com'
app.config['MAIL_PORT'] = 465
app.config['MAIL_USE_SSL'] = True
app.config['MAIL_USERNAME'] = 'info@roomiejoin.com'
app.config['MAIL_PASSWORD'] = '31122002Sh.'

mail = Mail(app)

@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        name = request.form.get("name")
        email = request.form.get("email")
        subject = request.form.get("subject")
        message = request.form.get("message")

        if not (name and email and subject and message):
            flash("Please fill in all fields.", "error")
            return redirect("/contact")

        with open("messages.txt", "a", encoding="utf-8") as f:
            f.write(f"\nName: {name}\nEmail: {email}\nSubject: {subject}\nMessage: {message}\n---\n")

        try:
            msg = Message(subject=f"Contact from {name}",
                          sender="info@roomiejoin.com",
                          reply_to=email,
                          recipients=["info@roomiejoin.com"])
            msg.body = f"From: {name} <{email}>\n\nSubject: {subject}\n\nMessage:\n{message}"
            mail.send(msg)
        except Exception as e:
            print("Email not sent:", e)
            flash("Message saved but email not sent.", "warning")

        flash("Your message has been sent successfully!", "success")
        return redirect("/contact")

    return render_template("contact.html")
# ------------------ SIGNUP ------------------
@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        email = request.form['email']
        password_hash = hashlib.sha256(request.form['password'].encode()).hexdigest()
        full_name = request.form['full_name']
        role = request.form['role']
        try:
            res = supabase.table("users").insert({
                "email": email, "password_hash": password_hash, "full_name": full_name, "role": role
            }).execute()
            if res and res.data:
                user_id = res.data[0]['id']
                print("✅ Signup successful:", user_id)
                return redirect(url_for('owner_profile' if role=="owner" else 'student_profile', user_id=user_id))
        except Exception as e:
            print("❌ Exception during signup:", e)
            return "Signup failed", 500
    return render_template('auth/signup.html')


# ------------------ LOGIN ------------------
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password_hash = hashlib.sha256(request.form['password'].encode()).hexdigest()
        try:
            res = supabase.table("users").select("*").eq("email", email).eq("password_hash", password_hash).execute()
            user = res.data
            if user:
                session['user_id'] = user[0]['id']
                session['role'] = user[0]['role']
                session['user_name'] = user[0]['full_name']  # for header letter

                # ✅ Agar student hai, profile load karo:
                if user[0]['role'] == "student":
                    profile_res = supabase.table("student_profiles").select("*").eq("user_id", user[0]['id']).single().execute()
                    if profile_res and profile_res.data:
                        profile = profile_res.data
                        # session me preferences store karo:
                        session['pref_budget_min'] = profile.get('budget_min')
                        session['pref_budget_max'] = profile.get('budget_max')
                        session['pref_city'] = profile.get('city')
                        session['pref_institute'] = profile.get('institute_id')  # or nearest_university if that matches
                        session['pref_gender'] = profile.get('gender')

                print(f"✅ Login success: {user[0]['role']} ID={user[0]['id']}")
                return redirect(url_for('student_dashboard' if user[0]['role']=="student" else 'owner_dashboard'))
        except Exception as e:
            print("❌ Exception during login:", e)
            return "Login failed", 500
    return render_template('auth/login.html')



# ------------------ OWNER PROFILE ------------------
@app.route('/owner-profile', methods=['GET', 'POST'])
def owner_profile():
    user_id = request.args.get('user_id') or session.get('user_id')
    if not user_id:
        return redirect(url_for('login'))

    if request.method == 'POST':
        profile_pic = request.files.get('profile_picture')
        profile_pic_url = None
        if profile_pic:
            filename = f"{user_id}_owner_{secure_filename(profile_pic.filename)}"
            try:
                supabase.storage.from_('documents').upload(
                    f"owner_profiles/{filename}", 
                    profile_pic.read(), 
                    {"content-type": profile_pic.mimetype}
                )
                profile_pic_url = f"{SUPABASE_URL}/storage/v1/object/public/documents/owner_profiles/{filename}"
            except Exception as e:
                print("❌ Upload error:", e)

        data = {
            "user_id": user_id,
            "phone": request.form.get('phone'),
            "cnic": request.form.get('cnic'),
            "bio": request.form.get('bio'),
            "profile_picture": profile_pic_url
        }
        try:
            supabase.table("owner_profiles").insert(data).execute()
            print("✅ Owner profile saved")
        except Exception as e:
            print("❌ Insert error:", e)
            return "Profile save failed", 500

        # ✅ Redirect to owner dashboard
        return redirect(url_for('owner_dashboard'))

    return render_template('owner/complete_profile.html', user_id=user_id)



# ------------------ STUDENT PROFILE ------------------
@app.route('/student-profile', methods=['GET', 'POST'])
def student_profile():
    user_id = request.args.get('user_id') or session.get('user_id')
    if not user_id:
        return redirect(url_for('login'))

    # ✅ Fetch institutes list
    institutes = supabase.table("institutes").select("*").execute().data or []
    # ✅ Fetch cities list
    cities_res = supabase.table("cities").select("id, name").order("name", desc=False).execute()
    cities = cities_res.data or []

    # ✅ Fetch existing student profile
    profile_res = supabase.table("student_profiles").select("*").eq("user_id", user_id).execute()
    student = profile_res.data[0] if profile_res.data else {}


    if request.method == 'POST':
        form = request.form
        profile_pic, student_card = request.files.get('profile_picture'), request.files.get('student_card_image')
        profile_pic_url = student_card_url = None

        if profile_pic:
            filename = f"{user_id}_student_{secure_filename(profile_pic.filename)}"
            supabase.storage.from_('documents').upload(
                f"student_profiles/{filename}",
                profile_pic.read(),
                {"content-type": profile_pic.mimetype}
            )
            profile_pic_url = f"{SUPABASE_URL}/storage/v1/object/public/documents/student_profiles/{filename}"

        if student_card:
            filename = f"{user_id}_card_{secure_filename(student_card.filename)}"
            supabase.storage.from_('documents').upload(
                f"student_cards/{filename}",
                student_card.read(),
                {"content-type": student_card.mimetype}
            )
            student_card_url = f"{SUPABASE_URL}/storage/v1/object/public/documents/student_cards/{filename}"

        # ✅ Read night_owl checkbox value
        night_owl = 'night_owl' in form

        data = {
            "user_id": user_id,
            "gender": form.get('gender'),
            "age": int(form.get('age', 0)),
            "phone": form.get('phone'),
            "city": form.get('city'),
            "institute_id": form.get('institute_id'),
            "budget_min": int(form.get('budget_min', 0)),
            "budget_max": int(form.get('budget_max', 0)),
            "cleanliness_level": int(form.get('cleanliness_level', 5)),
            "noise_tolerance": int(form.get('noise_tolerance', 5)),
            "smoking_preference": form.get('smoking_preference'),
            "bio": form.get('bio'),
            "night_owl": night_owl
        }

        if profile_pic_url:
            data["profile_picture"] = profile_pic_url
        if student_card_url:
            data["student_card_image"] = student_card_url

        try:
            supabase.table("student_profiles").upsert(data).execute()  # ✅ use upsert to insert/update
            print("✅ Student profile saved")
        except Exception as e:
            print("❌ Insert/Update error:", e)
            return "Profile save failed", 500

        return redirect(url_for('student_dashboard'))

    return render_template('student/complete_profile.html',
                           user_id=user_id,
                           institutes=institutes,
                           cities=cities,
                           student=student)  # ✅ pass student to template

# ------------------ OWNER DASHBOARD ------------------
@app.route('/owner/dashboard')
def owner_dashboard():
    user_id = session.get('user_id')
    if not user_id or session.get('role') != "owner":
        return redirect(url_for('login'))

    # Check verification
    profile_res = supabase.table("owner_profiles").select("is_verified").eq("user_id", user_id).single().execute()
    if not profile_res or not profile_res.data or not profile_res.data.get('is_verified'):
        return "⛔ Your account is not verified yet. Please wait for admin approval.", 403

    # Owner basic data
    owner = supabase.table("users").select("full_name").eq("id", user_id).single().execute().data

    # Load owner rooms + slots_left
    rooms_res = supabase.table("rooms").select("*").eq("owner_id", user_id).execute()
    rooms = rooms_res.data or []

    for room in rooms:
        occupants_res = supabase.table('student_rooms').select('student_id, joined_at').eq('room_id', room['id']).execute()
        occupants = occupants_res.data or []
        slots_left = room.get('capacity', 0) - len(occupants)
        room['slots_left'] = slots_left
        room['occupants'] = occupants

    # Load notifications (if you want)
    notifications_res = supabase.table("notifications").select("*").eq("user_id", user_id).order("created_at", desc=True).execute()
    notifications = notifications_res.data or []

    return render_template('owner/dashboard.html', owner=owner, rooms=rooms, notifications=notifications)

# ------------------ ADD ROOM ------------------
from time import time

@app.route('/owner/add-room', methods=['GET', 'POST'])
def add_room():
    user_id = session.get('user_id')
    if not user_id:
        return redirect(url_for('login'))

    institutes = []
    cities = []
    try:
        institutes = supabase.table("institutes").select("id, name").execute().data or []
        cities = supabase.table("cities").select("name").execute().data or []
    except Exception as e:
        print("❌ Failed to load institutes or cities:", e)

    if request.method == 'POST':
        form = request.form
        file = request.files.get('image')
        image_url = None

        if file:
            timestamp = int(time())
            filename = f"{user_id}_{timestamp}_{secure_filename(file.filename)}"
            try:
                supabase.storage.from_('documents').upload(
                    f"room_images/{filename}",
                    file.read(),
                    {"content-type": file.mimetype}
                )
                image_url = f"{SUPABASE_URL}/storage/v1/object/public/documents/room_images/{filename}"
                print("✅ Image uploaded:", image_url)
            except Exception as e:
                print("❌ Upload failed:", e)
                return "File upload failed", 500

        try:
            # ✅ Get selected institute UUID from form
            selected_institute_id = form.get('institute_id')
            selected_institute = next((i for i in institutes if i['id'] == selected_institute_id), None)
            selected_institute_name = selected_institute['name'] if selected_institute else None

            # ✅ Room type and conditional capacity logic
            room_type = form.get('room_type')
            if room_type in ['shared', 'studio']:
                capacity = int(form.get('capacity', 2))
            else:
                capacity = 1  # default for 'single'

            # ✅ Insert room
            room_res = supabase.table("rooms").insert({
                "owner_id": user_id,
                "title": form.get('title'),
                "description": form.get('description'),
                "rent_amount": int(form.get('price', 0)),
                "city": form.get('location'),
                "area": form.get('area'),
                "address": form.get('address'),
                "gender_preference": form.get('gender_preference'),
                "room_type": room_type,
                "institute_id": selected_institute_id,
                "nearest_university": selected_institute_name,
                "capacity": capacity,
                "is_available": True,
                "image_url": image_url
            }).execute()

            new_room_id = room_res.data[0]['id']

            # ✅ Insert room facilities
            supabase.table("room_facilities").insert({
                "room_id": new_room_id,
                "wifi": 'wifi' in form,
                "ac": 'ac' in form,
                "heater": 'heater' in form,
                "laundry": 'laundry' in form,
                "parking": 'parking' in form,
                "kitchen_access": 'kitchen_access' in form,
                "furnished": 'furnished' in form,
                "security": 'security' in form
            }).execute()

            print("✅ Room & facilities added successfully")
            return redirect(url_for('owner_dashboard'))

        except Exception as e:
            print("❌ Failed to insert room:", e)
            return "Failed to add room", 500

    return render_template('owner/add_room.html', institutes=institutes, cities=cities)

@app.route('/owner/room/<room_id>')
def owner_view_room(room_id):
    user_id = session.get('user_id')
    if not user_id:
        return redirect(url_for('login'))

    try:
        # Fetch room details by room_id and check owner_id matches
        room = supabase.table("rooms").select("*").eq("id", room_id).eq("owner_id", user_id).single().execute().data
        if not room:
            return "Room not found or access denied", 404

        # Fetch facilities if any
        facilities = supabase.table("room_facilities").select("*").eq("room_id", room_id).single().execute().data or {}

        # If nearest_university is stored as id, fetch its name
        institute = None
        if room.get('nearest_university'):
            res = supabase.table("institutes").select("name").eq("id", room['nearest_university']).single().execute()
            institute = res.data.get('name') if res.data else None

    except Exception as e:
        print("❌ Failed to load room detail:", e)
        return "Error loading room detail", 500

    return render_template('owner/view_room.html', room=room, facilities=facilities, institute=institute)

def calculate_match_score(student, roommates):
    if not roommates:
        return 100
    total = 0
    for rm in roommates:
        score = 0
        if rm.get('gender') == student.get('gender'):
            score += 20
        if abs((rm.get('budget_max') or 0) - (student.get('budget_max') or 0)) < 2000:
            score += 20
        if rm.get('night_owl') == student.get('night_owl'):
            score += 20
        if rm.get('cleanliness_level') == student.get('cleanliness_level'):
            score += 20
        if rm.get('smoking_preference') == student.get('smoking_preference'):
            score += 20
        total += score
    return total / len(roommates)
# ------------------ STUDENT DASHBOARD ------------------
@app.route('/student/dashboard')
def student_dashboard():
    user_id = session.get('user_id')
    if not user_id or session.get('role') != "student":
        return redirect(url_for('login'))

    # ✅ Load profile
    try:
        profile_res = supabase.table("student_profiles").select("*").eq("user_id", user_id).execute()
        profile = profile_res.data[0] if profile_res.data and len(profile_res.data) > 0 else {}
    except Exception as e:
        print(f"Error loading profile: {e}")
        profile = {}

    if not profile.get('is_verified'):
        return "⛔ Your account is not verified yet. Please wait for admin approval.", 403
    user = session.get('user') 
    notifications = supabase.table("notifications").select("*").eq("user_id", user_id).order("created_at", desc=True).execute().data or []

    # ✅ Cities & institutes
    cities_res = supabase.table("cities").select("name").execute()
    institutes_res = supabase.table("institutes").select("id, name, city").eq("is_verified", True).execute()
    cities = sorted({c['name'] for c in cities_res.data if c.get('name')}) if cities_res.data else []
    institutes = institutes_res.data if institutes_res.data else []

    # ✅ Filters from URL
    reset = request.args.get('reset')
    city = request.args.get('city', '').strip()
    min_price = request.args.get('min_price', '').strip()
    max_price = request.args.get('max_price', '').strip()
    gender = request.args.get('gender', '').strip()
    institute_id = request.args.get('institute_id', '').strip()
    room_type = request.args.get('room_type', '').strip()
    min_rating = request.args.get('min_rating', '').strip()
    wifi = request.args.get('wifi')
    furnished = request.args.get('furnished')
    ac = request.args.get('ac')
    heater = request.args.get('heater')
    laundry = request.args.get('laundry')
    parking = request.args.get('parking')
    kitchen = request.args.get('kitchen_access')
    security = request.args.get('security')

    url_filters_provided = bool(city or min_price or max_price or gender or institute_id or 
                                room_type or min_rating or any([wifi, furnished, ac, heater, laundry, parking, kitchen, security]))

    if not url_filters_provided and not reset:
        pref_city = session.get('pref_city') or profile.get('city')
        pref_budget_min = session.get('pref_budget_min')
        pref_budget_max = session.get('pref_budget_max')
        pref_gender = session.get('pref_gender') or profile.get('gender')
        pref_institute = session.get('pref_institute') or profile.get('institute_id') or profile.get('institute')

        if pref_institute:
            try:
                pref_institute = str(pref_institute)
                if '-' not in pref_institute:  # likely a name
                    lookup = supabase.table("institutes").select("id").eq("name", pref_institute).execute()
                    if lookup.data:
                        pref_institute = lookup.data[0]['id']
                    else:
                        pref_institute = None
            except Exception as e:
                print(f"[Institute Lookup Error] {e}")
                pref_institute = None

        if not city and pref_city:
            city = pref_city
        if not min_price and pref_budget_min:
            min_price = str(pref_budget_min)
        if not max_price and pref_budget_max:
            max_price = str(pref_budget_max)
        if not gender and pref_gender:
            gender = pref_gender
        if not institute_id and pref_institute:
            institute_id = pref_institute

    # ✅ Normalize values
    city = city if city else None
    min_price = min_price if min_price else None
    max_price = max_price if max_price else None
    institute_id = str(institute_id) if institute_id else None
    room_type = room_type if room_type else None
    min_rating = min_rating if min_rating else None

    # ✅ Auto enforce user's gender
    user_gender = profile.get('gender')  # "male" or "female"
    if user_gender:
        gender = user_gender

    # ✅ Pagination
    page = request.args.get('page', default=1, type=int)
    per_page = 9
    offset = (page - 1) * per_page

    # ✅ filters dict
    filters = {
        "city": city,
        "min_price": min_price,
        "max_price": max_price,
        "gender": gender,
        "institute_id": institute_id,
        "room_type": room_type,
        "min_rating": min_rating,
        "wifi": wifi,
        "furnished": furnished,
        "ac": ac,
        "heater": heater,
        "laundry": laundry,
        "parking": parking,
        "kitchen_access": kitchen,
        "security": security
    }

    try:
        if institute_id:
            query = supabase.table("rooms").select("*, institutes(id, name, city)").eq("is_available", True).eq("institute_id", institute_id)
        else:
            query = supabase.table("rooms").select("*, institutes(id, name, city)").eq("is_available", True)

        if city:
            query = query.ilike("city", f"%{city}%")
        if min_price:
            query = query.gte("rent_amount", int(min_price))
        if max_price:
            query = query.lte("rent_amount", int(max_price))
        if gender:
            query = query.eq("gender_preference", gender)
        if room_type:
            query = query.eq("room_type", room_type)
        if min_rating:
            query = query.gte("average_rating", float(min_rating))

        all_rooms = query.order("created_at", desc=True).execute().data or []

    except Exception as e:
        print(f"Database query error: {e}")
        all_rooms = []

    # ✅ Amenity filtering
    if any([wifi, furnished, ac, heater, laundry, parking, kitchen, security]):
        filtered_rooms = []
        for room in all_rooms:
            try:
                fac_res = supabase.table("room_facilities").select("*").eq("room_id", room['id']).execute()
                fac = fac_res.data[0] if fac_res.data else {}
                ok = True
                if wifi and not fac.get('wifi'): ok = False
                if furnished and not fac.get('furnished'): ok = False
                if ac and not fac.get('ac'): ok = False
                if heater and not fac.get('heater'): ok = False
                if laundry and not fac.get('laundry'): ok = False
                if parking and not fac.get('parking'): ok = False
                if kitchen and not fac.get('kitchen_access'): ok = False
                if security and not fac.get('security'): ok = False
                if ok:
                    filtered_rooms.append(room)
            except Exception as e:
                print(f"Amenity filter error: {e}")
                filtered_rooms.append(room)
        all_rooms = filtered_rooms

    # ✅ Pagination
    total_rooms = len(all_rooms)
    rooms = all_rooms[offset:offset + per_page]
    has_more = offset + per_page < total_rooms

    personalized_rooms = []

    for room in rooms:
        try:
            occupants = supabase.table('student_rooms').select('student_id, joined_at').eq('room_id', room['id']).execute().data or []
            slots_left = room.get('capacity', 0) - len(occupants)
            room['slots_left'] = slots_left
            if slots_left <= 0:
                continue

            roommate_ids = [o['student_id'] for o in occupants]
            if roommate_ids:
                try:
                    profiles = supabase.table('student_profiles').select('id, user_id').in_('id', roommate_ids).execute().data or []
                    user_ids = [p['user_id'] for p in profiles if p.get('user_id')]
                    users = supabase.table('users').select('id, full_name').in_('id', user_ids).execute().data or []
                    id_to_name = {u['id']: u['full_name'] for u in users}
                    id_to_userid = {p['id']: p['user_id'] for p in profiles}
                    for occ in occupants:
                        uid = id_to_userid.get(occ['student_id'])
                        occ['full_name'] = id_to_name.get(uid, 'Unknown')
                except:
                    for occ in occupants:
                        occ['full_name'] = 'Unknown'

            room['occupants'] = occupants

            try:
                roommates_profiles = supabase.table('student_profiles').select("*").in_('id', roommate_ids).execute().data or []
                room['match_percentage'] = calculate_match_score(profile, roommates_profiles)
            except:
                room['match_percentage'] = 50

            personalized_rooms.append(room)

        except Exception as e:
            print(f"Error processing room {room.get('id')}: {e}")
            room['slots_left'] = room.get('capacity', 1)
            room['occupants'] = []
            room['match_percentage'] = 50
            personalized_rooms.append(room)

    try:
        personalized_rooms.sort(key=lambda x: x.get('match_percentage', 0), reverse=True)
    except:
        pass

    return render_template('student/dashboard.html',
                       rooms=personalized_rooms,
                       filters=filters,
                       cities=cities,
                       institutes=institutes,
                       notifications=notifications,
                       page=page,
                       has_more=has_more,
                       profile=profile,
                       user = user)  # ✅ add this



# ------------------ VIEW ROOM ------------------
@app.route('/room/<room_id>')
def view_room(room_id):
    user_id = session.get('user_id')

    room = supabase.table("rooms").select("*").eq("id", room_id).single().execute().data
    facilities = supabase.table("room_facilities").select("*").eq("room_id", room_id).single().execute().data or {}
    images = supabase.table("room_images").select("*").eq("room_id", room_id).execute().data or []
    reviews_res = supabase.table("reviews").select("*").eq("room_id", room_id).order("created_at", desc=True).execute()
    reviews = reviews_res.data or []
    avg_rating = round(sum(r['rating'] for r in reviews)/len(reviews), 1) if reviews else None

    # Check if current user has favorited this room
    is_favorite = False
    if user_id:
        fav_res = supabase.table("favorites").select("id").eq("user_id", user_id).eq("room_id", room_id).execute()
        is_favorite = bool(fav_res and fav_res.data)

    # ✅ Load occupants (students who booked this room)
    occupants_res = supabase.table("student_rooms").select("student_id").eq("room_id", room_id).execute()
    occupant_ids = [o['student_id'] for o in occupants_res.data or []]

    occupants = []
    if occupant_ids:
        # Step 1: get student_profiles
        profiles = supabase.table("student_profiles").select("id, user_id, profile_picture, bio").in_("id", occupant_ids).execute().data or []
        
        user_ids = [p['user_id'] for p in profiles if p.get('user_id')]
        
        # Step 2: get full names from users table
        users = supabase.table("users").select("id, full_name").in_("id", user_ids).execute().data or []
        id_to_name = {u['id']: u['full_name'] for u in users}

        # Step 3: merge into occupants list
        for p in profiles:
            occupants.append({
                "profile_picture": p.get('profile_picture'),
                "bio": p.get('bio'),
                "full_name": id_to_name.get(p['user_id'], "Unknown"),
                "user_id": p.get('user_id')   # ✅ include user_id here
            })

    return render_template("student/room_detail.html",
        room=room,
        facilities=facilities,
        images=images,
        reviews=reviews,
        avg_rating=avg_rating,
        is_favorite=is_favorite,
        occupants=occupants
    )
# ------------------ BOOK ROOM ------------------
@app.route('/room/<room_id>/book', methods=['POST'])
def book_room(room_id):
    user_id = session.get('user_id')
    if not user_id or session.get('role') != "student":
        flash("Please log in as a student to book a room.", "warning")
        return redirect(url_for('login'))

    message = request.form.get('message', '')

    try:
        # Step 1: Check if booking already exists
        existing = supabase.table("bookings") \
            .select("id") \
            .eq("student_id", user_id) \
            .eq("room_id", room_id) \
            .maybe_single() \
            .execute()

        if existing and existing.data:
            flash("You have already requested a booking for this room.", "info")
            return redirect(url_for('view_room', room_id=room_id))

        # Step 2: Get the room owner
        room = supabase.table("rooms") \
            .select("owner_id") \
            .eq("id", room_id) \
            .maybe_single() \
            .execute()

        if not room or not room.data:
            flash("Room not found.", "danger")
            return redirect(url_for('view_room', room_id=room_id))

        owner_id = room.data["owner_id"]

        # Step 3: Insert booking with owner_id
        supabase.table("bookings").insert({
            "student_id": user_id,
            "room_id": room_id,
            "owner_id": owner_id,
            "message": message
        }).execute()

        flash("Booking request submitted successfully! The owner will contact you soon.", "success")

    except Exception as e:
        print("❌ Booking failed:", e)
        flash("Could not complete your booking. Please try again.", "danger")

    return redirect(url_for('view_room', room_id=room_id))
# ------------------ OWNER VIEW & UPDATE REQUESTS ------------------
@app.route('/owner/requests')
def view_requests():
    user_id = session.get('user_id')
    if not user_id: return redirect(url_for('login'))
    requests = supabase.table("bookings").select("*").eq("owner_id", user_id).execute().data
    return render_template('owner/view_requests.html', requests=requests)


# ✏️ Updated function name and endpoint
@app.route('/owner/update-booking-status/<booking_id>/<new_status>', methods=['POST'])
def owner_update_booking_status(booking_id, new_status):
    user_id = session.get('user_id')
    if not user_id:
        return redirect(url_for('login'))

    try:
        res = supabase.table("bookings") \
            .update({"status": new_status}) \
            .eq("id", booking_id).execute()

        if res and res.data:
            booking = res.data[0]
            student_user_id = booking["student_id"]
            room_id = booking["room_id"]
            message = f"Your booking request for room #{room_id} was {new_status}."

            # ✅ Insert notification
            supabase.table("notifications").insert({
                "user_id": student_user_id,
                "message": message
            }).execute()

            if new_status == 'approved':
                # Step (a): get student_profile_id from student_profiles table
                profile_res = supabase.table('student_profiles') \
                    .select('id').eq('user_id', student_user_id).single().execute()
                student_profile_id = profile_res.data.get('id')

                # ✅ Insert occupant
                supabase.table('student_rooms').insert({
                    "room_id": room_id,
                    "student_id": student_profile_id
                }).execute()
                print("✅ Student added to occupants")

                # Step (b): Check current occupants & capacity
                occupants_res = supabase.table('student_rooms').select('id').eq('room_id', room_id).execute()
                occupants_count = len(occupants_res.data or [])

                room_res = supabase.table("rooms").select("capacity").eq("id", room_id).single().execute()
                capacity = room_res.data.get('capacity', 0)

                if occupants_count >= capacity:
                    supabase.table("rooms").update({"is_available": False}).eq("id", room_id).execute()
                    print("✅ Room auto disabled (slots full)")

            print("✅ Done")
        else:
            print(f"❌ Failed to update booking: {res}")
    except Exception as e:
        print("❌ Exception while updating booking:", e)
        return "Update failed", 500

    return redirect(url_for('view_requests'))



# ------------------ STUDENT: Bookings & Notifications ------------------
@app.route('/student/bookings')
def student_bookings():
    user_id = session.get('user_id')
    if not user_id:
        flash("Please log in to view your bookings.", "warning")
        return redirect(url_for('login'))
    
    try:
        bookings_res = supabase.table("bookings") \
            .select("*") \
            .eq("student_id", user_id) \
            .order("created_at", desc=True) \
            .execute()
        bookings = bookings_res.data or []
    except Exception as e:
        print("❌ Failed to load bookings:", e)
        flash("Could not load your bookings. Please try again later.", "danger")
        bookings = []

    return render_template("student/bookings.html", bookings=bookings)


@app.route('/student/notifications')
def student_notifications():
    user_id = session.get('user_id')
    if not user_id: return redirect(url_for('login'))
    notifications = supabase.table("notifications").select("*").eq("user_id", user_id).order("created_at", desc=True).execute().data or []
    return render_template("student/notifications.html", notifications=notifications)

@app.route('/room/<room_id>/add-review', methods=['POST'])
def add_review(room_id):
    user_id = session.get('user_id')
    if not user_id or session.get('role') != "student":
        flash("Please log in as a student to add a review.", "warning")
        return redirect(url_for('login'))
    
    rating = int(request.form.get('rating', 0))
    comment = request.form.get('comment', '')

    try:
        # check if already reviewed
        existing = supabase.table("reviews") \
            .select("id") \
            .eq("student_id", user_id) \
            .eq("room_id", room_id) \
            .execute().data

        if existing:
            flash("You have already reviewed this room.", "info")
        else:
            supabase.table("reviews").insert({
                "room_id": room_id,
                "student_id": user_id,
                "rating": rating,
                "comment": comment
            }).execute()
            flash("Review submitted successfully!", "success")
    except Exception as e:
        print("❌ Review insert failed:", e)
        flash("Something went wrong. Please try again later.", "danger")

    return redirect(url_for('view_room', room_id=room_id))


# ------------------ PUBLIC PROFILE VIEW ------------------
@app.route('/profile/<user_id>')
def public_profile(user_id):
    try:
        # Logged-in user
        logged_in_id = session.get('user_id')

        # Basic user data (jis ka profile dekhna h)
        user_res = supabase.table("users").select("id, full_name, role").eq("id", user_id).single().execute()
        if not user_res or not user_res.data:
            return "User not found", 404
        user = user_res.data

        # Vars
        owner_data, student_data = {}, {}
        owner_rooms, avg_rating = [], None
        total_bookings, pending_bookings, approved_bookings = 0, 0, 0

        if user['role'] == 'owner':
            # Owner profile data
            owner_res = supabase.table("owner_profiles").select("*").eq("user_id", user_id).single().execute()
            owner_data = owner_res.data if owner_res and owner_res.data else {}

            # Rooms
            rooms_res = supabase.table("rooms").select("*").eq("owner_id", user_id).execute()
            owner_rooms = rooms_res.data if rooms_res and rooms_res.data else []

            # ✅ Owner ke bookings count (owner ke rooms pe jo bookings aayi hain)
            if owner_rooms:
                room_ids = [room['id'] for room in owner_rooms]
                
                # Total bookings on owner's rooms
                bookings_res = supabase.table("bookings").select("id, status").in_("room_id", room_ids).execute()
                if bookings_res and bookings_res.data:
                    bookings = bookings_res.data
                    total_bookings = len(bookings)
                    pending_bookings = len([b for b in bookings if b['status'] == 'pending'])
                    approved_bookings = len([b for b in bookings if b['status'] == 'approved'])

            # Ratings
            if owner_rooms:
                room_ids = [r['id'] for r in owner_rooms]
                reviews_res = supabase.table("reviews").select("rating").in_("room_id", room_ids).execute()
                reviews = reviews_res.data if reviews_res and reviews_res.data else []
                if reviews:
                    avg_rating = round(sum(r['rating'] for r in reviews) / len(reviews), 1)

        elif user['role'] == 'student':
            # Student profile data
            student_res = supabase.table("student_profiles").select("*").eq("user_id", user_id).single().execute()
            student_data = student_res.data if student_res and student_res.data else {}

            # ✅ Student ke bookings count (student ne jo bookings ki hain)
            bookings_res = supabase.table("bookings").select("id, status").eq("student_id", user_id).execute()
            if bookings_res and bookings_res.data:
                bookings = bookings_res.data
                total_bookings = len(bookings)
                pending_bookings = len([b for b in bookings if b['status'] == 'pending'])
                approved_bookings = len([b for b in bookings if b['status'] == 'approved'])

            # Institute name
            if student_data.get('institute_id'):
                inst_res = supabase.table("institutes").select("name").eq("id", student_data['institute_id']).single().execute()
                student_data['institute_name'] = inst_res.data['name'] if inst_res and inst_res.data else "Unknown Institute"
            
            # ✅ Debug: Student data check karo
            print(f"🔍 Student Data: {student_data}")
            print(f"📊 Available columns: {list(student_data.keys()) if student_data else 'No data'}")

        # ✅ Render same template for both
        return render_template(
            "public_profile.html",
            user=user,
            owner_data=owner_data,
            owner_rooms=owner_rooms,
            avg_rating=avg_rating,
            student_data=student_data,
            total_bookings=total_bookings,
            pending_bookings=pending_bookings,
            approved_bookings=approved_bookings,
            is_owner=(logged_in_id == user_id)
        )

    except Exception as e:
        print("❌ Public Profile Error:", e)
        return "Internal Server Error", 500
# ------------------ Edit profile ------------------
@app.route('/edit_profile', methods=['GET', 'POST'])
def edit_profile():
    user_id = session.get('user_id')
    if not user_id:
        return redirect(url_for('login'))

    # Get user basic info (with role)
    user_res = supabase.table("users").select("id, full_name, email, role").eq("id", user_id).single().execute()
    user = user_res.data
    if not user:
        return "User not found", 404

    role = user["role"]

    if request.method == 'POST':
        full_name = request.form.get("full_name")
        phone = request.form.get("phone")
        city_name = request.form.get("city")
        bio = request.form.get("bio")

        # Update users table (common)
        supabase.table("users").update({
            "full_name": full_name
        }).eq("id", user_id).execute()

        if role == "student":
            institute_id = request.form.get("institute_id")
            supabase.table("student_profiles").update({
                "phone": phone,
                "city": city_name,
                "institute_id": institute_id,
                "bio": bio
            }).eq("user_id", user_id).execute()
        
        elif role == "owner":
            cnic = request.form.get("cnic")
            gender = request.form.get("gender")
            supabase.table("owner_profiles").update({
                "phone": phone,
                "city": city_name,
                "cnic": cnic,
                "gender": gender,
                "bio": bio
            }).eq("user_id", user_id).execute()

        return redirect(url_for('public_profile', user_id=user_id))

    # GET request: fetch profile based on role
    profile = {}
    if role == "student":
        profile_res = supabase.table("student_profiles").select("phone, city, institute_id, bio").eq("user_id", user_id).single().execute()
        profile = profile_res.data

        # Dropdown data
        cities_res = supabase.table("cities").select("id, name").execute()
        institutes_res = supabase.table("institutes").select("id, name").execute()

        return render_template(
            "edit_profile.html",
            user=user,
            profile=profile,
            role=role,
            cities=cities_res.data,
            institutes=institutes_res.data
        )

    elif role == "owner":
        profile_res = supabase.table("owner_profiles").select("phone, city, cnic, gender, bio").eq("user_id", user_id).single().execute()
        profile = profile_res.data

        # Dropdown data
        cities_res = supabase.table("cities").select("id, name").execute()

        return render_template(
            "edit_profile.html",
            user=user,
            profile=profile,
            role=role,
            cities=cities_res.data
        )
# ------------------ ROOM CHAT VIEW ------------------
from flask import render_template, redirect, url_for, session
from datetime import datetime

@app.route('/messages/<room_id>/<other_user_id>')
def view_chat(room_id, other_user_id):
    user_id = session.get('user_id')
    user_type = session.get('user_type')  # To detect if owner or student

    if not user_id:
        return redirect(url_for('login'))

    try:
        # Fetch messages where the current user is sender or receiver
        res = supabase.table("messages") \
            .select("*") \
            .eq("room_id", room_id) \
            .or_(
                f"and(sender_id.eq.{user_id},receiver_id.eq.{other_user_id})"
                f",and(sender_id.eq.{other_user_id},receiver_id.eq.{user_id})"
            ) \
            .order("created_at").execute()

        messages = res.data if res and res.data else []

        # Parse created_at string into datetime object for sorting/formatting
        for msg in messages:
            if msg.get('created_at'):
                try:
                    msg['created_at_obj'] = datetime.fromisoformat(msg['created_at'].replace('Z', '+00:00'))
                except Exception as e:
                    print("❌ Date parse failed:", e)
                    msg['created_at_obj'] = None

        # Fetch other user's name
        user_res = supabase.table("users").select("full_name").eq("id", other_user_id).single().execute()
        other_user_name = user_res.data['full_name'] if user_res and user_res.data else "Unknown"

    except Exception as e:
        print("❌ Error loading messages or user name:", e)
        messages = []
        other_user_name = "Unknown"

    return render_template(
        "chat/chat_page.html",
        messages=messages,
        room_id=room_id,
        other_user_id=other_user_id,
        other_user_name=other_user_name,
        user_type=user_type  # Useful for back button logic in Jinja
    )





# ------------------ SEND MESSAGE (emit real-time) ------------------
@app.route('/send-message', methods=['POST'])
def send_message():
    user_id = session.get('user_id')
    if not user_id: return redirect(url_for('login'))

    room_id = request.form.get('room_id')
    receiver_id = request.form.get('receiver_id')
    text = request.form.get('text')

    if text:
        try:
            res = supabase.table("messages").insert({
                "sender_id": user_id,
                "receiver_id": receiver_id,
                "room_id": room_id,
                "text": text
            }).execute()
            new_msg = res.data[0]

            # Emit real-time to room
            socketio.emit('new_message', {
                'id': new_msg['id'],
                'text': new_msg['text'],
                'sender_id': new_msg['sender_id'],
                'created_at': new_msg['created_at']
            }, room=room_id)
            print("✅ Message saved & emitted")
        except Exception as e:
            print("❌ Failed to send message:", e)

    return redirect(url_for('view_chat', room_id=room_id, other_user_id=receiver_id))

# ------------------ SOCKET.IO JOIN EVENT ------------------
@socketio.on('join')
def handle_join(data):
    room = data.get('room')
    if room:
        join_room(room)
        print(f"✅ User joined room {room}")
        
# ------------------ START CHAT ------------------
@app.route('/start-chat', methods=['POST'])
def start_chat():
    user_id = session.get('user_id')
    if not user_id: return redirect(url_for('login'))

    room_id = request.form.get('room_id')
    receiver_id = request.form.get('receiver_id')

    print(f"DEBUG: room_id={room_id}, receiver_id={receiver_id}")

    if not room_id or not receiver_id:
        print("❌ Missing room_id or receiver_id")
        return "Bad request", 400

    try:
        supabase.table("messages").select("id") \
            .eq("room_id", room_id) \
            .in_("sender_id", [user_id, receiver_id]) \
            .in_("receiver_id", [user_id, receiver_id]) \
            .limit(1).execute()
    except Exception as e:
        print("❌ Check existing chat failed:", e)
        return "Internal Server Error", 500

    return redirect(url_for('view_chat', room_id=room_id, other_user_id=receiver_id))




@app.route('/messages')
def messages_inbox():
    user_id = session.get('user_id')
    if not user_id: return redirect(url_for('login'))

    try:
        res = supabase.table("messages") \
            .select("room_id,sender_id,receiver_id") \
            .or_(f"sender_id.eq.{user_id},receiver_id.eq.{user_id}").execute()
        all_msgs = res.data or []
        print("🔍 Loaded messages:", all_msgs)

        threads, seen = [], set()
        for msg in all_msgs:
            sender_id = msg.get("sender_id")
            receiver_id = msg.get("receiver_id")
            if sender_id and receiver_id:
                other_id = receiver_id if sender_id == user_id else sender_id
                key = (msg["room_id"], other_id)
                if key not in seen:
                    seen.add(key)
                    user_res = supabase.table("users").select("full_name").eq("id", other_id).single().execute()
                    other_name = user_res.data.get("full_name", "Unknown") if user_res and user_res.data else "Unknown"

                    threads.append({
                        "room_id": msg["room_id"],
                        "other_user_id": other_id,
                        "other_user_name": other_name
                    })
        print("✅ Threads loaded:", len(threads))
    except Exception as e:
        print("❌ Inbox load failed:", e)
        return "Internal Server Error", 500

    return render_template("chat/inbox.html", threads=threads)

from flask import session
from datetime import datetime, timezone

# ------------------ Socket.IO join event ------------------
@socketio.on('join')
def handle_join(data):
    room = data.get('room')
    join_room(room)
    print(f"✅ User joined room {room}")

    user_id = session.get('user_id')
    if user_id:
        try:
            now_iso = datetime.now(timezone.utc).isoformat()
            supabase.table("users").update({"last_seen": now_iso}).eq("id", user_id).execute()
            print("✅ Updated last_seen on join")
        except Exception as e:
            print("❌ Failed to update last_seen:", e)

# ------------------ Socket.IO disconnect event ------------------
@socketio.on('disconnect')
def handle_disconnect():
    user_id = session.get('user_id')
    if user_id:
        try:
            now_iso = datetime.now(timezone.utc).isoformat()
            supabase.table("users").update({"last_seen": now_iso}).eq("id", user_id).execute()
            print("✅ Updated last_seen on disconnect")
        except Exception as e:
            print("❌ Failed to update last_seen on disconnect:", e)

# ------------------ API: Get user online status ------------------
@app.route('/api/get-user-status')
def get_user_status():
    user_id = request.args.get('user_id')
    if not user_id:
        return jsonify({'is_online': False})

    try:
        user = supabase.table("users").select("last_seen").eq("id", user_id).single().execute()
        last_seen = user.data.get("last_seen") if user and user.data else None

        if last_seen:
            # Convert to aware datetime
            last_seen_dt = datetime.fromisoformat(last_seen.replace('Z', '+00:00'))
            now_dt = datetime.now(timezone.utc)
            diff = (now_dt - last_seen_dt).total_seconds()

            is_online = diff < 30  # online if seen in last 30 sec
            last_seen_human = last_seen_dt.strftime("%Y-%m-%d %H:%M")

            return jsonify({'is_online': is_online, 'last_seen_human': last_seen_human})
        else:
            return jsonify({'is_online': False})
    except Exception as e:
        print("❌ get-user-status error:", e)
        return jsonify({'is_online': False})

    
@socketio.on('typing')
def handle_typing(data):
    room = data.get('room')
    sender_id = session.get('user_id')
    if room and sender_id:
        emit('user_typing', {'user_id': sender_id}, room=room, include_self=False)
        print(f"✏️ Typing event from {sender_id} in room {room}")

@socketio.on('stop_typing')
def handle_stop_typing(data):
    room = data.get('room')
    sender_id = session.get('user_id')
    if room and sender_id:
        emit('user_stop_typing', {'user_id': sender_id}, room=room, include_self=False)
        print(f"🛑 Stop typing event from {sender_id} in room {room}")



@app.route('/edit-message/<msg_id>', methods=['POST'])
def edit_message(msg_id):
    user_id = session.get('user_id')
    new_text = request.form.get('text')

    if not user_id or not new_text: return 'Bad request', 400

    try:
        msg_res = supabase.table("messages").select("room_id,sender_id").eq("id", msg_id).single().execute()
        msg = msg_res.data
        if msg and msg['sender_id'] == user_id:
            supabase.table("messages").update({"text": new_text}).eq("id", msg_id).execute()

            # emit update
            socketio.emit('message_edited', {'msg_id': msg_id, 'text': new_text}, room=msg['room_id'])
            print(f"✏️ Message edited & event emitted: {msg_id}")
        else:
            print("❌ Edit denied: not owner")
    except Exception as e:
        print("❌ Edit failed:", e)
        return "Edit failed", 500

    return '', 204

@app.route('/add-favorite/<room_id>')
def add_favorite(room_id):
    user_id = session.get('user_id')
    if not user_id: return redirect(url_for('login'))
    try:
        supabase.table("favorites").insert({
            "student_id": user_id,
            "room_id": room_id
        }).execute()
        print("✅ Room added to favorites")
    except Exception as e:
        print("❌ Failed to add favorite:", e)
    return redirect(request.referrer or url_for('student_dashboard'))

@app.route('/remove-favorite/<room_id>')
def remove_favorite(room_id):
    user_id = session.get('user_id')
    if not user_id: return redirect(url_for('login'))
    try:
        supabase.table("favorites").delete().eq("student_id", user_id).eq("room_id", room_id).execute()
        print("✅ Room removed from favorites")
    except Exception as e:
        print("❌ Failed to remove favorite:", e)
    return redirect(request.referrer or url_for('student_dashboard'))

@app.route('/my-favorites')
def my_favorites():
    user_id = session.get('user_id')
    if not user_id: return redirect(url_for('login'))
    try:
        fav_res = supabase.table("favorites").select("room_id").eq("student_id", user_id).execute()
        favorite_ids = [f['room_id'] for f in fav_res.data] if fav_res and fav_res.data else []

        rooms = []
        if favorite_ids:
            rooms_res = supabase.table("rooms").select("*").in_("id", favorite_ids).execute()
            rooms = rooms_res.data if rooms_res and rooms_res.data else []
    except Exception as e:
        print("❌ Failed to load favorites:", e)
        rooms = []

    return render_template('student/favorites.html', rooms=rooms)

@app.route('/toggle-favorite/<room_id>', methods=['POST'])
def toggle_favorite(room_id):
    user_id = session.get('user_id')
    if not user_id:
        return redirect(url_for('login'))

    try:
        # Check if favorite already exists
        res = supabase.table("favorites").select("id").eq("user_id", user_id).eq("room_id", room_id).execute()
        if res and res.data:
            # Remove from favorites
            fav_id = res.data[0]['id']
            supabase.table("favorites").delete().eq("id", fav_id).execute()
            print("✅ Removed from favorites")
        else:
            # Add to favorites
            supabase.table("favorites").insert({"user_id": user_id, "room_id": room_id}).execute()
            print("✅ Added to favorites")
    except Exception as e:
        print("❌ toggle-favorite error:", e)

    return redirect(url_for('view_room', room_id=room_id))

@app.route('/student/favorites')
def student_favorites():
    user_id = session.get('user_id')
    if not user_id:
        return redirect(url_for('login'))
    try:
        # get list of room_ids
        fav_res = supabase.table("favorites").select("room_id").eq("user_id", user_id).execute()
        fav_room_ids = [r["room_id"] for r in fav_res.data] if fav_res and fav_res.data else []
        print("⭐ Fav IDs:", fav_room_ids)
        rooms = []
        if fav_room_ids:
            rooms_res = supabase.table("rooms").select("*").in_("id", fav_room_ids).execute()
            rooms = rooms_res.data if rooms_res and rooms_res.data else []
        return render_template("student/favorites.html", rooms=rooms)
    except Exception as e:
        print("❌ Favorites load error:", e)
        return "Internal Server Error", 500

# 📍 Show all rooms for public
@app.route('/explore')
def explore_rooms():
    city = request.args.get('city')
    min_price = request.args.get('min_price')
    max_price = request.args.get('max_price')
    gender = request.args.get('gender')

    query = supabase.table("rooms").select("*").eq("is_available", True)
    if city: query = query.ilike("city", f"%{city}%")
    if min_price: query = query.gte("rent_amount", int(min_price))
    if max_price: query = query.lte("rent_amount", int(max_price))
    if gender: query = query.eq("gender_preference", gender)

    rooms = query.execute().data or []

    # Add slots_left for each room
    for room in rooms:
        occupants_res = supabase.table('student_rooms').select('student_id').eq('room_id', room['id']).execute()
        occupants = occupants_res.data or []
        slots_left = room.get('capacity', 0) - len(occupants)
        room['slots_left'] = slots_left
        room['match_percentage'] = 100  # default match for public

    logged_in = bool(session.get('user_id'))
    return render_template('public/explore.html', rooms=rooms, logged_in=logged_in)
# 📍 Detail page
@app.route('/room/<room_id>')
def public_room_detail(room_id):
    if not session.get('user_id'):
        return redirect(url_for('signup'))

    room = supabase.table("rooms").select("*").eq("id", room_id).single().execute().data
    facilities = supabase.table("room_facilities").select("*").eq("room_id", room_id).single().execute().data
    owner = supabase.table("users").select("full_name").eq("id", room["owner_id"]).single().execute().data

    return render_template('public/room_detail.html', room=room, facilities=facilities, owner=owner)

# ------------------ RUN ------------------
if __name__ == '__main__':
    app.run(debug=True, port=5001)