from flask import Blueprint, render_template, request, redirect, url_for, session , jsonify
from supabase import create_client
from config import SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY
from datetime import datetime
import csv
from io import StringIO
from flask import Response
from collections import Counter

# Supabase client
supabase = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)

# Blueprint
admin_bp = Blueprint('admin', __name__, template_folder='../templates/admin')

from flask import Blueprint, render_template, request, redirect, url_for, session, flash

admin_bp = Blueprint('admin', __name__, url_prefix='/admin')

# Hardcoded admin password (better: use env variable)
ADMIN_SECRET = "MySuperSecret123"

@admin_bp.route('/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        password = request.form.get('password')
        if password == ADMIN_SECRET:
            session['is_admin'] = True
            return redirect(url_for('admin.dashboard'))
        else:
            flash('Incorrect password!', 'danger')
    return render_template('admin/admin_login.html')


# ------------------ Admin Dashboard ------------------
@admin_bp.route('/dashboard')
def dashboard():
    # Check if the user is an admin
    if not session.get('is_admin'):
        return redirect(url_for('admin.admin_login'))

    try:
        users_count = supabase.table("users").select("id", count='exact').execute().count
        rooms_count = supabase.table("rooms").select("id", count='exact').execute().count
        bookings_count = supabase.table("bookings").select("id", count='exact').execute().count
    except Exception as e:
        print("❌ Dashboard load error:", e)
        users_count = rooms_count = bookings_count = 0

    return render_template('admin/dashboard.html',
        users_count=users_count,
        rooms_count=rooms_count,
        bookings_count=bookings_count
    )

# ------------------ View Users ------------------
@admin_bp.route('/users')
def view_users():
    users = supabase.table("users").select("*").execute().data or []
    return render_template('admin/users_list.html', users=users)

@admin_bp.route('/users/<user_id>')
def view_user_details(user_id):
    user = supabase.table("users").select("*").eq("id", user_id).single().execute().data

    # Also fetch student or owner profile
    profile = None
    if user['role'].lower() == 'student':
        res = supabase.table("student_profiles").select("*").eq("user_id", user_id).single().execute()
        profile = res.data if res and res.data else {}
    elif user['role'].lower() == 'owner':
        res = supabase.table("owner_profiles").select("*").eq("user_id", user_id).single().execute()
        profile = res.data if res and res.data else {}

    # Parse created_at
    if user and user.get('created_at'):
        try:
            user['created_at_dt'] = datetime.fromisoformat(user['created_at'].replace('Z', '+00:00'))
        except Exception as e:
            print("❌ Date parse failed:", e)
            user['created_at_dt'] = None
    else:
        user['created_at_dt'] = None

    return render_template('admin/user_detail.html', user=user, profile=profile)

# ------------------ Verify & Reject ------------------
@admin_bp.route('/users/<user_id>/verify', methods=['POST'])
def verify_user(user_id):
    try:
        role = request.form.get('role')
        if role == 'student':
            supabase.table("student_profiles").update({"is_verified": True}).eq("user_id", user_id).execute()
        elif role == 'owner':
            supabase.table("owner_profiles").update({"is_verified": True}).eq("user_id", user_id).execute()
        else:
            return "Invalid role", 400
        return redirect(url_for('admin.view_user_details', user_id=user_id))
    except Exception as e:
        print("❌ Verify user error:", e)
        return "Internal Server Error", 500

@admin_bp.route('/users/<user_id>/reject', methods=['POST'])
def reject_user(user_id):
    try:
        role = request.form.get('role')
        if role == 'student':
            supabase.table("student_profiles").update({"is_verified": False}).eq("user_id", user_id).execute()
        elif role == 'owner':
            supabase.table("owner_profiles").update({"is_verified": False}).eq("user_id", user_id).execute()
        else:
            return "Invalid role", 400
        return redirect(url_for('admin.view_user_details', user_id=user_id))
    except Exception as e:
        print("❌ Reject user error:", e)
        return "Internal Server Error", 500

@admin_bp.route('/rooms')
def view_rooms():
    rooms = supabase.table("rooms").select("*").execute().data or []
    return render_template('admin/rooms_list.html', rooms=rooms)


@admin_bp.route('/rooms/<room_id>')
def view_room_details(room_id):
    # Fetch room data
    room_res = supabase.table("rooms").select("*").eq("id", room_id).single().execute()
    room = room_res.data if room_res and room_res.data else {}

    # Convert created_at to datetime object
    if room.get('created_at'):
        try:
            room['created_at_dt'] = datetime.fromisoformat(room['created_at'].replace('Z', '+00:00'))
        except Exception:
            room['created_at_dt'] = None
    else:
        room['created_at_dt'] = None

    # Fetch owner data
    owner = {}
    if room.get('owner_id'):
        owner_res = supabase.table("users").select("full_name, email").eq("id", room["owner_id"]).single().execute()
        owner = owner_res.data if owner_res and owner_res.data else {}

        # Optionally fetch owner profile too (for phone, city, etc.)
        owner_profile_res = supabase.table("owner_profiles").select("*").eq("user_id", room["owner_id"]).single().execute()
        owner_profile = owner_profile_res.data if owner_profile_res and owner_profile_res.data else {}
    else:
        owner_profile = {}

    # Fetch facilities
    facilities_res = supabase.table("room_facilities").select("*").eq("room_id", room_id).execute()
    facilities = facilities_res.data if facilities_res and facilities_res.data else []

    return render_template('admin/room_detail.html',
        room=room,
        owner=owner,
        owner_profile=owner_profile,
        facilities=facilities
    )

# --------- Institute Management ---------
@admin_bp.route('/institutes')
def view_institutes():
    institutes = supabase.table("institutes").select("*").order("created_at").execute().data or []
    return render_template('admin/institutes_list.html', institutes=institutes)


@admin_bp.route('/institutes/add', methods=['GET', 'POST'])
def add_institute():
    if request.method == 'POST':
        name = request.form.get('name')
        city = request.form.get('city')
        type_ = request.form.get('type')
        try:
            supabase.table("institutes").insert({"name": name, "city": city, "type": type_}).execute()
        except Exception as e:
            print("❌ Add institute failed:", e)
        return redirect(url_for('admin.view_institutes'))
    return render_template('admin/add_edit_institute.html', mode='add')


@admin_bp.route('/institutes/edit/<institute_id>', methods=['GET', 'POST'])
def edit_institute(institute_id):
    if request.method == 'POST':
        name = request.form.get('name')
        city = request.form.get('city')
        type_ = request.form.get('type')
        try:
            supabase.table("institutes").update({"name": name, "city": city, "type": type_}).eq("id", institute_id).execute()
        except Exception as e:
            print("❌ Edit institute failed:", e)
        return redirect(url_for('admin.view_institutes'))
    institute = supabase.table("institutes").select("*").eq("id", institute_id).single().execute().data
    return render_template('admin/add_edit_institute.html', mode='edit', institute=institute)


@admin_bp.route('/institutes/delete/<institute_id>')
def delete_institute(institute_id):
    try:
        supabase.table("institutes").delete().eq("id", institute_id).execute()
    except Exception as e:
        print("❌ Delete institute failed:", e)
    return redirect(url_for('admin.view_institutes'))

# --------- Booking Overview + Dispute ---------
@admin_bp.route('/bookings')
def view_bookings():
    bookings = supabase.table("bookings").select("*").order("created_at").execute().data or []
    # Optional: fetch room & student names
    return render_template('admin/bookings_list.html', bookings=bookings)


@admin_bp.route('/bookings/mark-complete/<booking_id>')
def mark_booking_complete(booking_id):
    supabase.table("bookings").update({"status": "completed"}).eq("id", booking_id).execute()
    return redirect(url_for('admin.view_bookings'))


@admin_bp.route('/bookings/cancel/<booking_id>')
def cancel_booking(booking_id):
    supabase.table("bookings").update({"status": "cancelled"}).eq("id", booking_id).execute()
    return redirect(url_for('admin.view_bookings'))


@admin_bp.route('/bookings/dispute/<booking_id>', methods=['POST'])
def open_dispute(booking_id):
    reason = request.form.get('reason')
    supabase.table("bookings").update({"status": "disputed", "dispute_reason": reason}).eq("id", booking_id).execute()
    return redirect(url_for('admin.view_bookings'))

# -------- Notifications Panel --------
@admin_bp.route('/notifications')
def view_notifications():
    try:
        notifications = supabase.table("notifications").select("*").order("created_at desc").execute().data or []
    except Exception as e:
        print("❌ Load notifications failed:", e)
        notifications = []
    return render_template('admin/notifications_list.html', notifications=notifications)


@admin_bp.route('/notifications/send', methods=['GET', 'POST'])
def send_notification():
    if request.method == 'POST':
        user_id = request.form.get('user_id')
        title = request.form.get('title')
        message = request.form.get('message')
        try:
            supabase.table("notifications").insert({
                "user_id": user_id,
                "title": title,
                "message": message,
                "created_at": datetime.utcnow().isoformat()
            }).execute()
        except Exception as e:
            print("❌ Send notification failed:", e)
        return redirect(url_for('admin.view_notifications'))
    # get all users for dropdown
    users = supabase.table("users").select("id, full_name").execute().data or []
    return render_template('admin/send_notification.html', users=users)



import csv
from io import StringIO
from flask import Response

# ------------------ Export Users CSV ------------------
@admin_bp.route('/export/users')
def export_users():
    try:
        res = supabase.table("users").select("*").execute()
        users = res.data or []

        # CSV banaen
        si = StringIO()
        cw = csv.writer(si)
        cw.writerow(['ID','Full Name','Email','Role','Created At'])
        for u in users:
            cw.writerow([u['id'], u['full_name'], u['email'], u['role'], u.get('created_at','')])

        output = si.getvalue()
        return Response(output,
                        mimetype="text/csv",
                        headers={"Content-disposition":"attachment; filename=users.csv"})
    except Exception as e:
        print("❌ export_users error:", e)
        return "Error exporting users", 500


# ------------------ Export Rooms CSV ------------------
@admin_bp.route('/export/rooms')
def export_rooms():
    try:
        res = supabase.table("rooms").select("*").execute()
        rooms = res.data or []

        si = StringIO()
        cw = csv.writer(si)
        cw.writerow(['ID','Title','City','Rent Amount','Created At'])
        for r in rooms:
            cw.writerow([r['id'], r['title'], r['city'], r['rent_amount'], r.get('created_at','')])

        output = si.getvalue()
        return Response(output,
                        mimetype="text/csv",
                        headers={"Content-disposition":"attachment; filename=rooms.csv"})
    except Exception as e:
        print("❌ export_rooms error:", e)
        return "Error exporting rooms", 500


# ------------------ Export Bookings CSV ------------------
@admin_bp.route('/export/bookings')
def export_bookings():
    try:
        res = supabase.table("bookings").select("*").execute()
        bookings = res.data or []

        si = StringIO()
        cw = csv.writer(si)
        cw.writerow(['ID','Room ID','Student ID','Created At'])
        for b in bookings:
            cw.writerow([b['id'], b['room_id'], b['student_id'], b.get('created_at','')])

        output = si.getvalue()
        return Response(output,
                        mimetype="text/csv",
                        headers={"Content-disposition":"attachment; filename=bookings.csv"})
    except Exception as e:
        print("❌ export_bookings error:", e)
        return "Error exporting bookings", 500


# -------- Admin Chat Monitoring --------
# admin_routes.py (add inside admin_bp)

@admin_bp.route('/chat-monitoring')
def admin_chat_threads():
    try:
        # All messages (order by created_at)
        res = supabase.table("messages").select("*").order("created_at").execute()
        all_msgs = res.data or []

        threads = {}
        for msg in all_msgs:
            s = msg.get('sender_id')
            r = msg.get('receiver_id')
            room_id = msg.get('room_id')

            if s and r and room_id:
                # Unique key: room + both users sorted
                key = f"{room_id}-{min(s,r)}-{max(s,r)}"
                if key not in threads:
                    threads[key] = {
                        "room_id": room_id,
                        "user1_id": s,
                        "user2_id": r,
                        "last_msg": msg.get('text', ''),
                        "last_time": msg.get('created_at', '')
                    }

        # Enrich: get user names
        enriched_threads = []
        for t in threads.values():
            u1 = supabase.table("users").select("full_name").eq("id", t["user1_id"]).single().execute().data
            u2 = supabase.table("users").select("full_name").eq("id", t["user2_id"]).single().execute().data
            t["user1_name"] = u1["full_name"] if u1 else "Unknown"
            t["user2_name"] = u2["full_name"] if u2 else "Unknown"
            enriched_threads.append(t)

    except Exception as e:
        print("❌ Error loading chat threads:", e)
        enriched_threads = []

    return render_template('admin/chat_threads.html', threads=enriched_threads)

@admin_bp.route('/chat-monitoring/<room_id>/<user1_id>/<user2_id>')
def admin_chat_detail(room_id, user1_id, user2_id):
    try:
        res = supabase.table("messages").select("*") \
            .eq("room_id", room_id) \
            .or_(f"and(sender_id.eq.{user1_id},receiver_id.eq.{user2_id}),and(sender_id.eq.{user2_id},receiver_id.eq.{user1_id})") \
            .order("created_at").execute()
        messages = res.data or []

        u1 = supabase.table("users").select("full_name").eq("id", user1_id).single().execute().data
        u2 = supabase.table("users").select("full_name").eq("id", user2_id).single().execute().data

    except Exception as e:
        print("❌ Error loading chat detail:", e)
        messages = []
        u1 = {"full_name": "Unknown"}
        u2 = {"full_name": "Unknown"}

    return render_template('admin/chat_detail.html', messages=messages, user1=u1, user2=u2)


from datetime import datetime
from collections import Counter


# ------------------ Analytics Dashboard ------------------
@admin_bp.route('/analytics')
def analytics_dashboard():
    """
    Just renders the analytics page (charts will be loaded by AJAX).
    """
    return render_template('admin/analytics.html')


# ------------------ API: Room occupancy trends ------------------
@admin_bp.route('/api/analytics/booking-trends')
def booking_trends():
    try:
        res = supabase.table("bookings").select("created_at").execute()
        bookings = res.data or []

        # Convert created_at → month
        months = []
        for b in bookings:
            dt = datetime.fromisoformat(b['created_at'].replace('Z', '+00:00'))
            month = dt.strftime('%Y-%m')
            months.append(month)

        count = Counter(months)
        # convert to list of dicts
        data = [{"month": m, "count": c} for m, c in sorted(count.items())]
        return jsonify(data)
    except Exception as e:
        print("❌ booking-trends error:", e)
        return jsonify([])


@admin_bp.route('/api/analytics/top-students')
def top_students():
    try:
        res = supabase.table("bookings").select("student_id").execute()
        bookings = res.data or []

        count = Counter([b['student_id'] for b in bookings if b.get('student_id')])
        top = count.most_common(5)

        # Fetch student names
        student_ids = [sid for sid, c in top]
        students_data = supabase.table("users").select("id, full_name").in_("id", student_ids).execute().data or []
        id_to_name = {s['id']: s['full_name'] for s in students_data}

        data = [{"student_id": sid, "name": id_to_name.get(sid, "Unknown"), "count": c} for sid, c in top]
        return jsonify(data)
    except Exception as e:
        print("❌ top-students error:", e)
        return jsonify([])
    
# ------------------ API: Top rooms by bookings (with room title) ------------------
@admin_bp.route('/api/analytics/top-rooms')
def top_rooms():
    try:
        res = supabase.table("bookings").select("room_id").execute()
        bookings = res.data or []

        count = Counter([b['room_id'] for b in bookings if b.get('room_id')])
        top = count.most_common(5)
        
        # Fetch room titles
        room_ids = [rid for rid, c in top]
        rooms_data = supabase.table("rooms").select("id, title").in_("id", room_ids).execute().data or []
        id_to_title = {r['id']: r['title'] for r in rooms_data}

        data = [{"room_id": rid, "title": id_to_title.get(rid, "Unknown"), "count": c} for rid, c in top]
        return jsonify(data)
    except Exception as e:
        print("❌ top-rooms error:", e)
        return jsonify([])

# ------------------ API: New user signups per month ------------------
@admin_bp.route('/api/analytics/user-signups')
def user_signups():
    try:
        res = supabase.table("users").select("created_at").execute()
        users = res.data or []

        months = []
        for u in users:
            dt = datetime.fromisoformat(u['created_at'].replace('Z', '+00:00'))
            month = dt.strftime('%Y-%m')
            months.append(month)

        count = Counter(months)
        data = [{"month": m, "count": c} for m, c in sorted(count.items())]
        return jsonify(data)
    except Exception as e:
        print("❌ user-signups error:", e)
        return jsonify([])
# ✅ Verified vs unverified owners
@admin_bp.route('/api/analytics/owners-verification')
def owners_verification():
    try:
        res = supabase.table("owner_profiles").select("is_verified").execute()
        owners = res.data or []

        verified = sum(1 for o in owners if o.get('is_verified'))
        unverified = len(owners) - verified

        return jsonify({"verified": verified, "unverified": unverified})
    except Exception as e:
        print("❌ owners-verification error:", e)
        return jsonify({"verified": 0, "unverified": 0})

# ✅ Active rooms vs blocked rooms
@admin_bp.route('/api/analytics/rooms-status')
def rooms_status():
    try:
        res = supabase.table("rooms").select("is_available").execute()
        rooms = res.data or []

        active = sum(1 for r in rooms if r.get('is_available'))
        blocked = len(rooms) - active

        return jsonify({"active": active, "blocked": blocked})
    except Exception as e:
        print("❌ rooms-status error:", e)
        return jsonify({"active": 0, "blocked": 0})

# ✅ Institute-wise rooms count
@admin_bp.route('/api/analytics/rooms-by-institute')
def rooms_by_institute():
    try:
        res = supabase.table("rooms").select("nearest_university").execute()
        rooms = res.data or []

        count = Counter([r['nearest_university'] or 'Unknown' for r in rooms])
        data = [{"institute": k, "count": v} for k, v in sorted(count.items())]
        return jsonify(data)
    except Exception as e:
        print("❌ rooms-by-institute error:", e)
        return jsonify([])
    
    