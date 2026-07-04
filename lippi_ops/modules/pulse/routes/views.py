"""Page routes."""

from __future__ import annotations

from functools import wraps

from flask import Blueprint, redirect, render_template, session, url_for

views_bp = Blueprint('views', __name__)


def login_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return redirect('/login')
        return func(*args, **kwargs)

    return wrapper


def admin_required(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        if 'user_id' not in session:
            return redirect('/login')
        if session.get('user_role') != 'admin':
            return redirect(url_for('views.dashboard'))
        return func(*args, **kwargs)

    return wrapper


@views_bp.route('/login')
def login():
    return redirect('/login')


@views_bp.route('/logout')
def logout():
    session.clear()
    return redirect('/login')


@views_bp.route('/')
@login_required
def dashboard():
    return render_template('dashboard.html')


@views_bp.route('/devices')
@login_required
def devices():
    return render_template('devices.html')


@views_bp.route('/alerts')
@login_required
def alerts():
    return render_template('alerts_page.html')


@views_bp.route('/reports')
@login_required
def reports():
    return redirect(url_for('views.dashboard'))


@views_bp.route('/settings')
@admin_required
def settings():
    return render_template('settings.html')


@views_bp.route('/maintenance')
@admin_required
def maintenance():
    return redirect(url_for('views.dashboard'))


@views_bp.route('/trap-diagnostics')
@admin_required
def trap_diagnostics():
    return render_template('trap_diagnostics.html')


@views_bp.route('/categories')
@admin_required
def categories():
    return redirect('/cmdb/#categories')


@views_bp.route('/events')
@admin_required
def events():
    return render_template('events.html')


@views_bp.route('/users')
@admin_required
def users():
    return redirect(url_for('views.dashboard'))
