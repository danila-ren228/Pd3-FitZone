from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import psycopg2

DB_CONFIG = {
    'dbname': 'fitzone_db',
    'user': 'postgres',
    'password': '28112008DNM',
    'host': 'localhost',
    'port': '5432'
}

def get_db():
    return psycopg2.connect(**DB_CONFIG)

app = Flask(__name__)
app.secret_key = 'fitzone_secret_key'


# --- СТРАНИЦЫ ---
@app.route('/')
def index():
    notifications = []
    unread_count = 0
    if 'user_id' in session:
        try:
            conn = get_db()
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, message, is_read, created_at FROM notifications WHERE client_id = %s ORDER BY created_at DESC LIMIT 20",
                (session['user_id'],)
            )
            rows = cursor.fetchall()
            for r in rows:
                notifications.append({
                    'id': r[0],
                    'message': r[1],
                    'is_read': r[2],
                    'created_at': r[3].strftime("%d.%m.%Y %H:%M") if r[3] else ""
                })
                if not r[2]:
                    unread_count += 1
            cursor.close()
            conn.close()
        except Exception as e:
            print("Notif load error:", e)
    return render_template('index.html', notifications=notifications, unread_count=unread_count)

@app.route('/manager')
def manager_panel():
    if session.get('role') != 'manager':
        return redirect(url_for('index'))
    return render_template('manager.html')

@app.route('/admin')
def admin_panel():
    if session.get('role') != 'admin':
        return redirect(url_for('index'))
    return render_template('admin.html')

@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('index'))


# --- API АВТОРИЗАЦИИ И РЕГИСТРАЦИИ ---
@app.route('/api/login', methods=['POST'])
def login():
    data = request.get_json()
    login_val = (data.get('login') or '').strip()
    password_val = (data.get('password') or '').strip()
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT id, last_name, first_name, middle_name, role, password FROM clients WHERE phone = %s", (login_val,))
        user = cursor.fetchone()
        cursor.close()
        conn.close()

        is_valid = False
        stored_pw = ''
        if user:

            stored_pw = user[5] or ''
            try:
                is_valid = check_password_hash(stored_pw, password_val)
            except Exception:
                is_valid = False
        
        if is_valid or stored_pw == password_val:
            full_name = f"{user[1]} {user[2]} {user[3] or ''}".strip()
            session['user_id'] = user[0]
            session['user_name'] = full_name
            session['role'] = user[4]
            return jsonify({'status': 'success', 'role': user[4]}), 200
        else:
            return jsonify({'status': 'error', 'message': 'Неверный телефон(логин) или пароль'}), 401
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/register', methods=['POST'])
def register():
    data = request.get_json()
    last_name = (data.get('last_name') or '').strip()
    first_name = (data.get('first_name') or '').strip()
    middle_name = (data.get('middle_name') or '').strip() or None

    try:
        conn = get_db()
        cursor = conn.cursor()
        hashed_pw = generate_password_hash(data.get('password'))
        cursor.execute(
            "INSERT INTO clients (last_name, first_name, middle_name, phone, trainer_note, password, role) VALUES (%s, %s, %s, %s, %s, %s, 'user') RETURNING id",
            (last_name, first_name, middle_name, data.get('phone'), data.get('trainer_note'), hashed_pw)
        )


        new_user = cursor.fetchone()
        conn.commit()
        cursor.close()
        conn.close()

        # Автоматический вход сразу после регистрации
        if new_user:
            session['user_id'] = new_user[0]
            session['user_name'] = f"{last_name} {first_name} {middle_name or ''}".strip()
            session['role'] = 'user'
        return jsonify({'status': 'success'}), 200
    except psycopg2.IntegrityError:
        return jsonify({'status': 'error', 'message': 'Пользователь с таким телефоном уже существует'}), 400
    except Exception as e:
        print("ОШИБКА РЕГИСТРАЦИИ:", e)
        return jsonify({'status': 'error', 'message': str(e)}), 500

    
@app.route('/api/select-tariff', methods=['POST'])
def select_tariff():
    if not session.get('user_id'):
        return jsonify({'status': 'error', 'message': 'Сначала войдите в систему'}), 401
    data = request.get_json()
    tariff = data.get('tariff')
    if tariff not in ('Старт', 'Оптимальный', 'Премиум'):
        return jsonify({'status': 'error', 'message': 'Некорректный тариф'}), 400
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE clients SET tariff_id = (SELECT id FROM tariffs WHERE name = %s) WHERE id = %s",
            (tariff, session['user_id'])
        )
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({'status': 'success', 'tariff': tariff}), 200
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/user-tariff', methods=['GET'])
def get_user_tariff():
    if not session.get('user_id'):
        return jsonify({'tariff': None}), 401
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT t.name FROM clients c 
        LEFT JOIN tariffs t ON c.tariff_id = t.id 
        WHERE c.id = %s
    """, (session['user_id'],))
    row = cursor.fetchone()
    cursor.close()
    conn.close()
    return jsonify({'tariff': row[0] if row and row[0] else 'Не выбран'}), 200

@app.route('/api/trainers')
def get_trainers():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, CONCAT_WS(' ', last_name, first_name, middle_name) FROM trainers ORDER BY last_name")
    trainers = [{'id': r[0], 'name': r[1]} for r in cursor.fetchall()]
    cursor.close()
    conn.close()
    return jsonify(trainers)

# --- API РАСПИСАНИЯ ---
@app.route('/api/schedule', methods=['GET', 'POST', 'DELETE'])
def api_schedule():
    conn = get_db()
    cursor = conn.cursor()

    if request.method == 'GET':
        cursor.execute("""
            SELECT s.id, s.title, CONCAT_WS(' ', t.last_name, t.first_name), s.room, s.event_time, s.free_seats 
            FROM schedule s 
            LEFT JOIN trainers t ON s.trainer_id = t.id 
            ORDER BY s.event_time ASC
        """)

        rows = cursor.fetchall()
        schedule_list = []
        for r in rows:
            formatted_time = r[4].strftime("%d.%m.%Y %H:%M") if r[4] else ""
            schedule_list.append({
                'id': r[0],
                'title': r[1],
                'trainer': r[2] or 'Не назначен',
                'room': r[3],
                'event_time': formatted_time,
                'free_seats': r[5]
            })
        cursor.close()
        conn.close()
        return jsonify(schedule_list)

    elif request.method == 'POST':
        data = request.json
        title = data.get('title')
        trainer_id = data.get('trainer_id')
        room = data.get('room')
        event_time = data.get('event_time')
        free_seats = data.get('free_seats', 15)

        try:
            event_time = datetime.strptime(event_time, "%d.%m.%Y %H:%M")
        except ValueError:
            pass
        cursor.execute(
            "INSERT INTO schedule (title, trainer_id, room, event_time, free_seats) VALUES (%s, %s, %s, %s, %s)",
            (title, trainer_id, room, event_time, free_seats)
        )


        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({'status': 'success'})

    elif request.method == 'DELETE':
        workout_id = request.args.get('id')
        cursor.execute("DELETE FROM schedule WHERE id = %s", (workout_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({'status': 'success'})


# --- API ЗАПИСИ НА ЗАНЯТИЕ (УМЕНЬШЕНИЕ МЕСТ) ---
@app.route('/api/book', methods=['POST'])
def book_workout():
    if 'user_id' not in session:
        return jsonify({'status': 'error', 'message': 'Требуется авторизация'}), 401
    
    data = request.get_json()
    workout_id = data.get('workout_id')
    user_id = session['user_id']
    
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT tariff FROM clients WHERE id = %s", (user_id,))
        t_row = cursor.fetchone()
        user_tariff = t_row[0] if t_row and t_row[0] else 'Не выбран'

        if user_tariff == 'Не выбран':
            cursor.close()
            conn.close()
            return jsonify({'status': 'error', 'message': 'Сначала выберите абонемент в разделе «Абонементы»!'}), 403

        if user_tariff == 'Старт':
            cursor.execute("SELECT COUNT(*) FROM bookings WHERE client_id = %s AND status != 'Отклонено'", (user_id,))
            if cursor.fetchone()[0] >= 1:
                cursor.close()
                conn.close()
                return jsonify({'status': 'error', 'message': 'По тарифу «Старт» доступна только 1 активная запись. Перейдите на «Оптимальный»!'}), 403

        cursor.execute("SELECT free_seats FROM schedule WHERE id = %s", (workout_id,))
        workout = cursor.fetchone()
        
        if not workout or workout[0] <= 0:
            cursor.close()
            conn.close()
            return jsonify({'status': 'error', 'message': 'Нет свободных мест'}), 400
  
        cursor.execute(
            "SELECT id FROM bookings WHERE client_id = %s AND workout_id = %s AND status != 'Отклонено'",
            (user_id, workout_id)
        )
        if cursor.fetchone():
            cursor.close()
            conn.close()
            return jsonify({'status': 'error', 'message': 'Вы уже записаны на эту тренировку!'}), 400
   
        # В функции book_workout:
        cursor.execute("UPDATE schedule SET free_seats = free_seats - 1 WHERE id = %s", (workout_id,))
        cursor.execute(
            "INSERT INTO bookings (client_id, workout_id, status) VALUES (%s, %s, 'Ожидает')",
            (user_id, workout_id)
        )

        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({'status': 'success'}), 200
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

# --- API ЗАПИСИ НА ПЕРСОНАЛЬНЫЙ ТРЕНИНГ ---
@app.route('/api/book-personal', methods=['POST'])
def book_personal():
    if 'user_id' not in session:
        return jsonify({'status': 'error', 'message': 'Требуется авторизация'}), 401

    data = request.get_json()
    trainer = data.get('trainer')
    dt_raw = data.get('datetime', '').replace('T', ' ')
    goal = data.get('goal', '').strip()
    info = f"Персональная: {trainer} ({dt_raw})" + (f" — {goal}" if goal else "")

    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT tariff FROM clients WHERE id = %s", (session['user_id'],))
        t_row = cursor.fetchone()
        user_tariff = t_row[0] if t_row and t_row[0] else 'Не выбран'

        if user_tariff != 'Премиум':
            cursor.close()
            conn.close()
            return jsonify({'status': 'error', 'message': 'Персональный тренинг доступен только по абонементу «Премиум»!'}), 403

        cursor.execute(
            "INSERT INTO bookings (client_id, workout_id, status, custom_info) VALUES (%s, NULL, 'Ожидает', %s)",
            (session['user_id'], info)
        )
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({'status': 'success'}), 200
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

# --- API ОТМЕТКИ УВЕДОМЛЕНИЙ КАК ПРОЧИТАННЫХ ---
@app.route('/api/notifications/read', methods=['POST'])
def mark_notifications_read():
    if 'user_id' in session:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("UPDATE notifications SET is_read = TRUE WHERE client_id = %s", (session['user_id'],))
        conn.commit()
        cursor.close()
        conn.close()
    return jsonify({'status': 'success'}), 200

# --- API ЗАПИСЕЙ ТЕКУЩЕГО ПОЛЬЗОВАТЕЛЯ ("МОИ ТРЕНИРОВКИ") ---
@app.route('/api/my-bookings')
def api_my_bookings():
    if 'user_id' not in session:
        return jsonify([]), 401
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT b.id,
               COALESCE(s.title, b.custom_info, 'Тренировка') AS title,
               COALESCE(TO_CHAR(s.event_time, 'DD.MM.YYYY HH24:MI'), 'По согласованию') AS event_time,
               COALESCE(s.trainer, 'Персональный тренер') AS trainer,
               b.status
        FROM bookings b
        LEFT JOIN schedule s ON b.workout_id = s.id
        WHERE b.client_id = %s
        ORDER BY b.id DESC
    """, (session['user_id'],))
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return jsonify([
        {'id': r[0], 'title': r[1], 'time': r[2], 'trainer': r[3], 'status': r[4]}
        for r in rows
    ])


# --- API АДМИНИСТРАТОРА ---
@app.route('/api/admin/bookings')
def api_admin_bookings():
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            SELECT b.id, CONCAT_WS(' ', c.last_name, c.first_name, c.middle_name), c.phone, COALESCE(t.name, 'Не выбран'), c.trainer_note, s.title, b.status 
            FROM bookings b 
            JOIN clients c ON b.client_id = c.id 
            LEFT JOIN tariffs t ON c.tariff_id = t.id
            LEFT JOIN schedule s ON b.workout_id = s.id
        """)


    except Exception:
        conn.rollback()
        cursor.execute("""
            SELECT id, 'Клиент', '-', '-', '-', '-', 'Ожидает' FROM bookings
        """)
    rows = cursor.fetchall()
    bookings_list = []
    for r in rows:
        bookings_list.append({
            'id': r[0],
            'client_name': r[1],
            'phone': r[2],
            'tariff': r[3],
            'trainer_note': r[4],
            'workout_title': r[5],
            'status': r[6] if len(r) > 6 else 'Ожидает'
        })
    cursor.close()
    conn.close()
    return jsonify(bookings_list)

@app.route('/api/admin/booking/<int:booking_id>', methods=['POST'])
def update_booking_status(booking_id):
    if session.get('role') != 'admin':
        return jsonify({'status': 'error', 'message': 'Доступ запрещен'}), 403
        
    data = request.get_json()
    action = data.get('action')
    
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT b.client_id, b.workout_id, COALESCE(s.title, b.custom_info, 'Тренировка')
        FROM bookings b
        LEFT JOIN schedule s ON b.workout_id = s.id
        WHERE b.id = %s
    """, (booking_id,))
    booking_info = cursor.fetchone()
    
    if booking_info:
        client_id, workout_id, workout_title = booking_info
        if action == 'confirm':
            cursor.execute("UPDATE bookings SET status = 'Подтверждено' WHERE id = %s", (booking_id,))
            notif_text = f"✅ Ваша запись «{workout_title}» подтверждена администратором!"
            cursor.execute("INSERT INTO notifications (client_id, message) VALUES (%s, %s)", (client_id, notif_text))
        elif action == 'reject':
            if workout_id:
                cursor.execute("UPDATE schedule SET free_seats = free_seats + 1 WHERE id = %s", (workout_id,))
            cursor.execute("UPDATE bookings SET status = 'Отклонено' WHERE id = %s", (booking_id,))
            notif_text = f"❌ К сожалению, ваша запись «{workout_title}» была отклонена."
            cursor.execute("INSERT INTO notifications (client_id, message) VALUES (%s, %s)", (client_id, notif_text))
        
    conn.commit()
    cursor.close()
    conn.close()
    return jsonify({'status': 'success'}), 200

# --- API УПРАВЛЕНИЯ ПОЛЬЗОВАТЕЛЯМИ И РОЛЯМИ (ДЛЯ АДМИНИСТРАТОРА) ---
@app.route('/api/admin/users')
def api_admin_users():
    if session.get('role') != 'admin':
        return jsonify([]), 403
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, CONCAT_WS(' ', last_name, first_name, middle_name), phone, role FROM clients ORDER BY id ASC")
    users = [
        {'id': u_id, 'fullname': name, 'phone': phone, 'role': role}
        for u_id, name, phone, role in cursor.fetchall()
    ]
    cursor.close()
    conn.close()
    return jsonify(users)


@app.route('/api/admin/user/<int:user_id>/role', methods=['POST'])
def update_user_role(user_id):
    if session.get('role') != 'admin':
        return jsonify({'status': 'error', 'message': 'Доступ запрещен'}), 403
    if user_id == session.get('user_id'):
        return jsonify({'status': 'error', 'message': 'Нельзя изменить роль самому себе'}), 400

    new_role = request.get_json().get('role')
    if new_role not in ['user', 'manager', 'admin']:
        return jsonify({'status': 'error', 'message': 'Некорректная роль'}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("UPDATE clients SET role = %s WHERE id = %s", (new_role, user_id))
    conn.commit()
    cursor.close()
    conn.close()
    return jsonify({'status': 'success'}), 200

@app.route('/api/admin/create-manager', methods=['POST'])
def create_manager():
    if session.get('role') != 'admin':
        return jsonify({'status': 'error', 'message': 'Доступ запрещен'}), 403
    data = request.get_json()
    last_name = (data.get('last_name') or '').strip()
    first_name = (data.get('first_name') or '').strip()
    middle_name = (data.get('middle_name') or '').strip() or None
    phone = data.get('phone', '').strip()
    password = data.get('password', '').strip()
    if not last_name or not first_name or not phone or not password:
        return jsonify({'status': 'error', 'message': 'Заполните обязательные поля'}), 400
    try:
        conn = get_db()
        cursor = conn.cursor()
        hashed_pw = generate_password_hash(password)
        cursor.execute(
            "INSERT INTO clients (last_name, first_name, middle_name, phone, trainer_note, password, role) VALUES (%s, %s, %s, %s, 'Менеджер', %s, 'manager')",
            (last_name, first_name, middle_name, phone, hashed_pw)
        )

        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({'status': 'success'}), 200
    except psycopg2.IntegrityError:
        return jsonify({'status': 'error', 'message': 'Этот телефон/логин уже занят'}), 400
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/admin/user/<int:user_id>', methods=['DELETE'])
def delete_user(user_id):
    if session.get('role') != 'admin':
        return jsonify({'status': 'error', 'message': 'Доступ запрещен'}), 403
    if user_id == session.get('user_id'):
        return jsonify({'status': 'error', 'message': 'Нельзя удалить собственную учётную запись'}), 400
    try:
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("DELETE FROM clients WHERE id = %s", (user_id,))
        conn.commit()
        cursor.close()
        conn.close()
        return jsonify({'status': 'success'}), 200
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
