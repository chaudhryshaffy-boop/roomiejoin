from flask import Blueprint, redirect, request, session, url_for, render_template
from supabase import create_client
import os
from authlib.integrations.flask_client import OAuth

# Supabase config
SUPABASE_URL = os.environ.get('SUPABASE_URL')
SUPABASE_KEY = os.environ.get('SUPABASE_KEY')
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

# Blueprint
auth_bp = Blueprint('auth', __name__)

# OAuth config
oauth = OAuth()
google = oauth.register(
    name='google',
    client_id=os.environ.get('GOOGLE_CLIENT_ID'),
    client_secret=os.environ.get('GOOGLE_CLIENT_SECRET'),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile'}
)

# ------------------ Google login ------------------
@auth_bp.route('/login/google')
def google_login():
    redirect_uri = url_for('auth.google_callback', _external=True)
    return google.authorize_redirect(redirect_uri)

@auth_bp.route('/login/google/callback')
def google_callback():
    token = google.authorize_access_token()

    # ✅ Fix here: full URL required
    resp = google.get('https://openidconnect.googleapis.com/v1/userinfo')
    user_info = resp.json()

    email = user_info['email']
    full_name = user_info.get('name', '')

    res = supabase.table('users').select('*').eq('email', email).execute()
    existing_user = res.data[0] if res.data else None

    if existing_user:
        session['user_id'] = existing_user['id']
        session['role'] = existing_user['role']
        session['user_name'] = existing_user['full_name']

        # Agar role abhi tak set nahi hua
        if not existing_user['role']:
            return redirect(url_for('auth.choose_role'))

        if existing_user['role'] == "student":
            profile = supabase.table('student_profiles').select('*').eq('user_id', existing_user['id']).execute().data
            return redirect(url_for('student_dashboard') if profile else url_for('student_profile'))

        elif existing_user['role'] == "owner":
            profile = supabase.table('owner_profiles').select('*').eq('user_id', existing_user['id']).execute().data
            return redirect(url_for('owner_dashboard') if profile else url_for('owner_profile'))

    else:
        # Insert user with temporary 'student' role to pass DB constraint
        insert_res = supabase.table('users').insert({
            'email': email,
            'full_name': full_name,
            'role': 'student'  # Required by DB constraint
        }).execute()

        new_user_id = insert_res.data[0]['id']
        session['user_id'] = new_user_id
        session['user_name'] = full_name
        session['role'] = None  # So we still ask for role selection

        return redirect(url_for('auth.choose_role'))

# ------------------ Choose role ------------------
@auth_bp.route('/choose-role', methods=['GET', 'POST'])
def choose_role():
    user_id = session.get('user_id')
    if not user_id:
        return redirect(url_for('auth.google_login'))

    if request.method == 'POST':
        selected_role = request.form.get('role')
        supabase.table('users').update({'role': selected_role}).eq('id', user_id).execute()
        session['role'] = selected_role

        if selected_role == "student":
            return redirect(url_for('student_profile'))
        else:
            return redirect(url_for('owner_profile'))

    return render_template('auth/choose_role.html')
