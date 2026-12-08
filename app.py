import os, sqlite3, json, uuid, re
from pathlib import Path
from functools import wraps
from datetime import date, timedelta
from flask import Flask, render_template, request, redirect, url_for, flash, session, g, jsonify, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash

try:
    import psycopg2
    from psycopg2.extras import DictCursor
except ImportError:
    psycopg2 = None
    DictCursor = None

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'development-key-change-before-deployment')
DB = Path(__file__).with_name('database.db')
DATABASE_URL = os.environ.get('DATABASE_URL', '').strip()
IS_POSTGRES = bool(DATABASE_URL)


class PostgresCursor:
    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self.lastrowid = lastrowid

    def fetchone(self): return self._cursor.fetchone()
    def fetchall(self): return self._cursor.fetchall()
    def __iter__(self): return iter(self._cursor)
    def __getattr__(self, name): return getattr(self._cursor, name)


class PostgresConnection:
    """Small compatibility layer so existing parameterized queries keep working."""
    def __init__(self, raw):
        self.raw = raw
        self.last_id = None

    def execute(self, sql, params=()):
        statement = sql.strip()
        if re.match(r'(?is)^BEGIN\s+IMMEDIATE$', statement):
            statement = 'BEGIN'
        if re.match(r'(?is)^SELECT\s+last_insert_rowid\(\)', statement):
            cur = self.raw.cursor(cursor_factory=DictCursor)
            cur.execute('SELECT %s AS last_insert_rowid', (self.last_id,))
            return PostgresCursor(cur)

        # Translate SQLite date helpers used by the dashboard and reports.
        statement = statement.replace("date('now','localtime')", 'CURRENT_DATE')
        statement = statement.replace("date('now','-5 months')", "(CURRENT_DATE - INTERVAL '5 months')::date")
        statement = statement.replace("strftime('%Y-%m','now','localtime')", "TO_CHAR(CURRENT_TIMESTAMP, 'YYYY-MM')")
        statement = statement.replace("strftime('%Y-%m',sale_date)", "TO_CHAR(sale_date, 'YYYY-MM')")
        statement = statement.replace("strftime('%m',sale_date)", "EXTRACT(MONTH FROM sale_date)::integer")
        statement = re.sub(r'\bdate\((sale_date)\)', r'CAST(\1 AS DATE)', statement, flags=re.I)
        statement = statement.replace('?', '%s')

        is_insert = bool(re.match(r'(?is)^INSERT\s+INTO\s+', statement))
        if is_insert and 'RETURNING' not in statement.upper():
            statement = statement.rstrip().rstrip(';') + ' RETURNING id'
        cur = self.raw.cursor(cursor_factory=DictCursor)
        cur.execute(statement, params)
        inserted_id = None
        if is_insert:
            row = cur.fetchone()
            if row:
                inserted_id = row[0]
                self.last_id = inserted_id
        return PostgresCursor(cur, inserted_id)

    def commit(self): self.raw.commit()
    def rollback(self): self.raw.rollback()
    def close(self): self.raw.close()


def db():
    if 'db' not in g:
        if IS_POSTGRES:
            if psycopg2 is None:
                raise RuntimeError('PostgreSQL support is missing. Install requirements.txt.')
            url = DATABASE_URL.replace('postgres://', 'postgresql://', 1)
            raw = psycopg2.connect(url, cursor_factory=DictCursor, sslmode='require')
            g.db = PostgresConnection(raw)
        else:
            g.db = sqlite3.connect(DB)
            g.db.row_factory = sqlite3.Row
            g.db.execute('PRAGMA foreign_keys=ON')
    return g.db


@app.teardown_appcontext
def close_db(error=None):
    conn = g.pop('db', None)
    if conn is not None: conn.close()


def init_db():
    schema = '''
    CREATE TABLE IF NOT EXISTS businesses (
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
      phone TEXT, location TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
      plan TEXT NOT NULL DEFAULT 'Free', status TEXT NOT NULL DEFAULT 'active'
    );
    CREATE TABLE IF NOT EXISTS users (
      id INTEGER PRIMARY KEY AUTOINCREMENT, business_id INTEGER NOT NULL,
      full_name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
      role TEXT NOT NULL DEFAULT 'owner', created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
      FOREIGN KEY(business_id) REFERENCES businesses(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS products (
      id INTEGER PRIMARY KEY AUTOINCREMENT, business_id INTEGER NOT NULL,
      name TEXT NOT NULL, category TEXT, buying_price REAL NOT NULL, selling_price REAL NOT NULL,
      quantity INTEGER NOT NULL DEFAULT 0, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
      FOREIGN KEY(business_id) REFERENCES businesses(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS stock_movements (
      id INTEGER PRIMARY KEY AUTOINCREMENT, business_id INTEGER NOT NULL, product_id INTEGER NOT NULL,
      quantity INTEGER NOT NULL, unit_cost REAL NOT NULL, total_cost REAL NOT NULL,
      movement_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
      FOREIGN KEY(business_id) REFERENCES businesses(id) ON DELETE CASCADE,
      FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS sales (
      id INTEGER PRIMARY KEY AUTOINCREMENT, business_id INTEGER NOT NULL, product_id INTEGER NOT NULL,
      product_name TEXT NOT NULL, quantity INTEGER NOT NULL, buying_price REAL NOT NULL,
      selling_price REAL NOT NULL, total_revenue REAL NOT NULL, total_cost REAL NOT NULL,
      profit REAL NOT NULL, sale_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP, cashier_user_id INTEGER,
      payment_method TEXT NOT NULL DEFAULT 'Unknown',
      FOREIGN KEY(business_id) REFERENCES businesses(id) ON DELETE CASCADE,
      FOREIGN KEY(product_id) REFERENCES products(id) ON DELETE RESTRICT
    );
    CREATE INDEX IF NOT EXISTS idx_products_business ON products(business_id);
    CREATE INDEX IF NOT EXISTS idx_sales_business ON sales(business_id);
    CREATE TABLE IF NOT EXISTS offline_sale_sync (
      id INTEGER PRIMARY KEY AUTOINCREMENT, business_id INTEGER NOT NULL, client_sale_id TEXT NOT NULL,
      transaction_ref TEXT NOT NULL, first_sale_id INTEGER NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
      UNIQUE(business_id, client_sale_id),
      FOREIGN KEY(business_id) REFERENCES businesses(id) ON DELETE CASCADE
    );
    '''
    if IS_POSTGRES:
        url = DATABASE_URL.replace('postgres://', 'postgresql://', 1)
        raw = psycopg2.connect(url, sslmode='require')
        try:
            cur = raw.cursor()
            pg_schema = schema.replace('INTEGER PRIMARY KEY AUTOINCREMENT', 'SERIAL PRIMARY KEY').replace(' REAL ', ' DOUBLE PRECISION ')
            for statement in pg_schema.split(';'):
                if statement.strip(): cur.execute(statement)
            cur.execute("ALTER TABLE sales ADD COLUMN IF NOT EXISTS cashier_user_id INTEGER")
            cur.execute("ALTER TABLE sales ADD COLUMN IF NOT EXISTS payment_method TEXT NOT NULL DEFAULT 'Unknown'")
            cur.execute("ALTER TABLE sales ADD COLUMN IF NOT EXISTS transaction_ref TEXT")
            cur.execute('CREATE INDEX IF NOT EXISTS idx_sales_transaction ON sales(business_id, transaction_ref)')
            cur.execute('CREATE INDEX IF NOT EXISTS idx_sales_cashier ON sales(cashier_user_id)')
            raw.commit()
        except Exception:
            raw.rollback()
            raise
        finally:
            raw.close()
    else:
        with sqlite3.connect(DB) as c:
            c.execute('PRAGMA foreign_keys=ON')
            c.executescript(schema)
            sales_columns = {row[1] for row in c.execute('PRAGMA table_info(sales)').fetchall()}
            if 'cashier_user_id' not in sales_columns:
                c.execute('ALTER TABLE sales ADD COLUMN cashier_user_id INTEGER')
            if 'payment_method' not in sales_columns:
                c.execute("ALTER TABLE sales ADD COLUMN payment_method TEXT NOT NULL DEFAULT 'Unknown'")
            if 'transaction_ref' not in sales_columns:
                c.execute('ALTER TABLE sales ADD COLUMN transaction_ref TEXT')
            c.execute('CREATE INDEX IF NOT EXISTS idx_sales_transaction ON sales(business_id, transaction_ref)')
            c.execute('CREATE INDEX IF NOT EXISTS idx_sales_cashier ON sales(cashier_user_id)')


@app.template_filter('money')
def money(value): return f'{(value or 0):,.2f}'

@app.before_request
def load_user():
    g.user = None
    if session.get('user_id'):
        g.user = db().execute('''SELECT u.*,b.name AS business_name,b.status AS business_status
            FROM users u JOIN businesses b ON b.id=u.business_id WHERE u.id=?''',
            (session['user_id'],)).fetchone()
        if not g.user:
            session.clear()
        elif g.user['business_status'] != 'active':
            session.clear(); g.user = None

@app.context_processor
def inject_user(): return {'current_user': g.get('user')}

def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not g.user:
            flash('Please log in to continue.', 'error'); return redirect(url_for('login'))
        return fn(*args, **kwargs)
    return wrapped

def owner_required(fn):
    @wraps(fn)
    @login_required
    def wrapped(*args, **kwargs):
        if g.user['role'] != 'owner':
            flash('Only the business owner can perform this action.', 'error'); return redirect(url_for('dashboard'))
        return fn(*args, **kwargs)
    return wrapped

def tenant_id(): return g.user['business_id']

@app.route('/')
def index(): return redirect(url_for('dashboard') if g.user else url_for('login'))

@app.route('/register', methods=['GET','POST'])
def register():
    if g.user: return redirect(url_for('dashboard'))
    if request.method == 'POST':
        business = request.form.get('business_name','').strip()
        name = request.form.get('full_name','').strip()
        email = request.form.get('email','').strip().lower()
        phone = request.form.get('phone','').strip()
        location = request.form.get('location','').strip()
        password = request.form.get('password','')
        if not all([business,name,email,password]):
            flash('Complete all required fields.', 'error')
        elif len(password) < 8:
            flash('Password must contain at least 8 characters.', 'error')
        else:
            try:
                c = db(); cur = c.execute('INSERT INTO businesses(name,email,phone,location) VALUES(?,?,?,?)',(business,email,phone,location))
                bid = cur.lastrowid
                c.execute('INSERT INTO users(business_id,full_name,email,password_hash,role) VALUES(?,?,?,?,?)',
                    (bid,name,email,generate_password_hash(password),'owner'))
                c.commit(); session.clear(); session['user_id'] = c.execute('SELECT id FROM users WHERE email=?',(email,)).fetchone()['id']
                flash('Your business account is ready. Welcome to StockMaster!', 'success'); return redirect(url_for('dashboard'))
            except (sqlite3.IntegrityError, psycopg2.IntegrityError if psycopg2 else sqlite3.IntegrityError):
                db().rollback(); flash('That email address is already registered.', 'error')
    return render_template('register.html')

@app.route('/login', methods=['GET','POST'])
def login():
    if g.user: return redirect(url_for('dashboard'))
    if request.method == 'POST':
        email=request.form.get('email','').strip().lower(); password=request.form.get('password','')
        user=db().execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
        if user and check_password_hash(user['password_hash'],password):
            session.clear(); session['user_id']=user['id']; return redirect(url_for('dashboard'))
        flash('Incorrect email or password.', 'error')
    return render_template('login.html')

@app.route('/logout', methods=['GET', 'POST'])
def logout():
    # Server-side session invalidation is the source of truth. Do not rely on
    # client-side JavaScript or IndexedDB to complete the logout operation.
    session.clear()
    response = redirect(url_for('login'), code=303 if request.method == 'POST' else 302)
    response.delete_cookie(app.config.get('SESSION_COOKIE_NAME', 'session'), path=app.config.get('SESSION_COOKIE_PATH', '/'))
    response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0, private'
    response.headers['Pragma'] = 'no-cache'
    response.headers['Expires'] = '0'
    return response


@app.after_request
def prevent_authenticated_page_caching(response):
    # Prevent a browser from showing a previously authenticated page after logout.
    if g.get('user') is not None:
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0, private'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'
    return response

@app.route('/dashboard')
@login_required
def dashboard():
    bid=tenant_id(); c=db()
    total_products=c.execute('SELECT COUNT(*) FROM products WHERE business_id=?',(bid,)).fetchone()[0]
    stock_value=c.execute('SELECT COALESCE(SUM(quantity*buying_price),0) FROM products WHERE business_id=?',(bid,)).fetchone()[0]
    low_stock=c.execute('SELECT COUNT(*) FROM products WHERE business_id=? AND quantity BETWEEN 1 AND 5',(bid,)).fetchone()[0]
    out_of_stock=c.execute('SELECT COUNT(*) FROM products WHERE business_id=? AND quantity=0',(bid,)).fetchone()[0]
    totals=c.execute('SELECT COALESCE(SUM(total_revenue),0) revenue,COALESCE(SUM(profit),0) profit,COALESCE(SUM(quantity),0) units FROM sales WHERE business_id=?',(bid,)).fetchone()
    today_totals=c.execute("SELECT COALESCE(SUM(total_revenue),0) revenue FROM sales WHERE business_id=? AND date(sale_date)=date('now','localtime')",(bid,)).fetchone()
    stock_alerts=low_stock+out_of_stock
    recent=c.execute('''SELECT s.*,u.full_name AS cashier_name FROM sales s
        LEFT JOIN users u ON u.id=s.cashier_user_id AND u.business_id=s.business_id
        WHERE s.business_id=? ORDER BY s.id DESC LIMIT 8''',(bid,)).fetchall()
    monthly=c.execute('''SELECT strftime('%Y-%m',sale_date) AS "month", COALESCE(SUM(total_revenue),0) revenue
        FROM sales WHERE business_id=? AND date(sale_date)>=date('now','-5 months')
        GROUP BY strftime('%Y-%m',sale_date) ORDER BY month''',(bid,)).fetchall()
    return render_template('dashboard.html',total_products=total_products,stock_value=stock_value,low_stock=low_stock,out_of_stock=out_of_stock,total_sales=totals['revenue'],sales_today=today_totals['revenue'],stock_alerts=stock_alerts,total_profit=totals['profit'],total_items_sold=totals['units'],recent_sales=recent,monthly_sales=monthly)

@app.route('/products')
@login_required
def products():
    rows=db().execute('SELECT * FROM products WHERE business_id=? ORDER BY name',(tenant_id(),)).fetchall()
    return render_template('products.html',products=rows)

@app.route('/products/add',methods=['GET','POST'])
@owner_required
def add_product():
    if request.method=='POST':
        name=request.form.get('name','').strip(); category=request.form.get('category','').strip()
        try: buying=float(request.form['buying_price']); selling=float(request.form['selling_price']); qty=int(request.form['quantity'])
        except (ValueError,KeyError): flash('Enter valid prices and quantity.','error'); return redirect(url_for('add_product'))
        if not name or buying<=0 or selling<=0 or qty<0: flash('Enter a name, positive prices and a non-negative quantity.','error')
        else:
            c=db(); c.execute('INSERT INTO products(business_id,name,category,buying_price,selling_price,quantity) VALUES(?,?,?,?,?,?)',(tenant_id(),name,category,buying,selling,qty)); c.commit(); flash('Product added.','success'); return redirect(url_for('products'))
    return render_template('product_form.html',product=None)

@app.route('/products/<int:pid>/edit',methods=['GET','POST'])
@owner_required
def edit_product(pid):
    c=db(); p=c.execute('SELECT * FROM products WHERE id=? AND business_id=?',(pid,tenant_id())).fetchone()
    if not p: flash('Product not found.','error'); return redirect(url_for('products'))
    if request.method=='POST':
        try: name=request.form['name'].strip(); category=request.form.get('category','').strip(); buying=float(request.form['buying_price']); selling=float(request.form['selling_price']); qty=int(request.form['quantity'])
        except (ValueError,KeyError): flash('Enter valid product details.','error'); return redirect(url_for('edit_product',pid=pid))
        if not name or buying<=0 or selling<=0 or qty<0: flash('Check product details.','error')
        else: c.execute('UPDATE products SET name=?,category=?,buying_price=?,selling_price=?,quantity=? WHERE id=? AND business_id=?',(name,category,buying,selling,qty,pid,tenant_id())); c.commit(); flash('Product updated.','success'); return redirect(url_for('products'))
    return render_template('product_form.html',product=p)

@app.route('/products/<int:pid>/delete',methods=['POST'])
@owner_required
def delete_product(pid):
    c=db(); p=c.execute('SELECT id FROM products WHERE id=? AND business_id=?',(pid,tenant_id())).fetchone()
    if not p: flash('Product not found.','error')
    else:
        used=c.execute('SELECT 1 FROM sales WHERE product_id=? AND business_id=? UNION SELECT 1 FROM stock_movements WHERE product_id=? AND business_id=? LIMIT 1',(pid,tenant_id(),pid,tenant_id())).fetchone()
        if used: flash('This product has transaction history. Set its quantity to zero instead.','error')
        else: c.execute('DELETE FROM products WHERE id=? AND business_id=?',(pid,tenant_id())); c.commit(); flash('Product deleted.','success')
    return redirect(url_for('products'))

@app.route('/restock',methods=['GET','POST'])
@login_required
def restock():
    c=db(); bid=tenant_id()
    if request.method=='POST':
        try: pid=int(request.form['product_id']); qty=int(request.form['quantity']); payment_method=request.form.get('payment_method','').strip(); cost=float(request.form['buying_price'])
        except (ValueError,KeyError): flash('Enter valid restocking details.','error'); return redirect(url_for('restock'))
        p=c.execute('SELECT * FROM products WHERE id=? AND business_id=?',(pid,bid)).fetchone()
        if not p or qty<=0 or cost<=0: flash('Select a valid product, quantity and buying price.','error')
        else:
            new_qty=p['quantity']+qty; avg=((p['quantity']*p['buying_price'])+(qty*cost))/new_qty
            c.execute('UPDATE products SET quantity=?,buying_price=? WHERE id=? AND business_id=?',(new_qty,avg,pid,bid))
            c.execute('INSERT INTO stock_movements(business_id,product_id,quantity,unit_cost,total_cost) VALUES(?,?,?,?,?)',(bid,pid,qty,cost,qty*cost)); c.commit(); flash('Stock restocked.','success'); return redirect(url_for('restock'))
    products=c.execute('SELECT * FROM products WHERE business_id=? ORDER BY name',(bid,)).fetchall()
    history=c.execute('SELECT m.*,p.name product_name FROM stock_movements m JOIN products p ON p.id=m.product_id WHERE m.business_id=? ORDER BY m.id DESC LIMIT 100',(bid,)).fetchall()
    return render_template('restock.html',products=products,history=history)

@app.route('/sales',methods=['GET','POST'])
@login_required
def sales():
    c=db(); bid=tenant_id()
    if request.method=='POST':
        payment_method=request.form.get('payment_method','').strip()
        try:
            cart=json.loads(request.form.get('cart_items','[]'))
            if not isinstance(cart,list) or not cart: raise ValueError
            quantities={}
            for item in cart:
                pid=int(item.get('product_id',0)); qty=int(item.get('quantity',0))
                if pid<=0 or qty<=0: raise ValueError
                quantities[pid]=quantities.get(pid,0)+qty
        except (ValueError,TypeError,AttributeError,json.JSONDecodeError):
            flash('Add at least one product and enter valid quantities.','error'); return redirect(url_for('sales'))
        if payment_method not in ('Cash', 'M-Pesa'):
            flash('Choose Cash or M-Pesa as the payment method.','error'); return redirect(url_for('sales'))
        selected=[]
        for pid,qty in quantities.items():
            product=c.execute('SELECT * FROM products WHERE id=? AND business_id=?',(pid,bid)).fetchone()
            if not product:
                flash('One of the selected products is no longer available.','error'); return redirect(url_for('sales'))
            if qty>product['quantity']:
                flash(f"Insufficient stock for {product['name']}. Available: {product['quantity']}.",'error'); return redirect(url_for('sales'))
            selected.append((product,qty))
        transaction_ref=uuid.uuid4().hex[:12].upper()
        first_sale_id=None
        try:
            for product,qty in selected:
                revenue=product['selling_price']*qty; cost=product['buying_price']*qty
                c.execute("""INSERT INTO sales(business_id,product_id,product_name,quantity,buying_price,selling_price,total_revenue,total_cost,profit,cashier_user_id,payment_method,transaction_ref)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",(bid,product['id'],product['name'],qty,product['buying_price'],product['selling_price'],revenue,cost,revenue-cost,g.user['id'],payment_method,transaction_ref))
                if first_sale_id is None: first_sale_id=c.execute('SELECT last_insert_rowid()').fetchone()[0]
                c.execute('UPDATE products SET quantity=quantity-? WHERE id=? AND business_id=?',(qty,product['id'],bid))
            c.commit()
        except Exception:
            c.rollback(); raise
        flash(f'Sale completed successfully for {len(selected)} product item(s). Stock updated.','success')
        return redirect(url_for('receipt', sale_id=first_sale_id))
    products=c.execute('SELECT * FROM products WHERE business_id=? ORDER BY name',(bid,)).fetchall()
    return render_template('sales.html',products=products)

@app.route('/api/offline-data')
@login_required
def offline_data():
    c=db(); bid=tenant_id()
    products=c.execute('SELECT id,name,selling_price,buying_price,quantity FROM products WHERE business_id=? ORDER BY name',(bid,)).fetchall()
    business=c.execute('SELECT name,phone,location FROM businesses WHERE id=?',(bid,)).fetchone()
    response=jsonify({'business_id':bid,'business':dict(business),'cashier':g.user['full_name'],
        'products':[{'id':p['id'],'name':p['name'],'price':p['selling_price'],'cost':p['buying_price'],'stock':p['quantity']} for p in products]})
    response.headers['Cache-Control']='no-store'
    return response

@app.route('/api/offline-sales',methods=['POST'])
@login_required
def sync_offline_sale():
    c=db(); bid=tenant_id(); payload=request.get_json(silent=True) or {}
    client_sale_id=str(payload.get('client_sale_id','')).strip()
    payment_method=payload.get('payment_method')
    items=payload.get('items')
    if not client_sale_id or len(client_sale_id)>100 or payment_method not in ('Cash','M-Pesa') or not isinstance(items,list) or not items:
        return jsonify({'error':'Invalid offline sale details.'}),400
    c.execute('BEGIN IMMEDIATE')
    existing=c.execute('SELECT transaction_ref,first_sale_id FROM offline_sale_sync WHERE business_id=? AND client_sale_id=?',(bid,client_sale_id)).fetchone()
    if existing:
        c.rollback()
        return jsonify({'ok':True,'duplicate':True,'transaction_ref':existing['transaction_ref'],'first_sale_id':existing['first_sale_id']}),200
    quantities={}
    try:
        for item in items:
            pid=int(item.get('product_id',0)); qty=int(item.get('quantity',0))
            if pid<=0 or qty<=0: raise ValueError
            quantities[pid]=quantities.get(pid,0)+qty
    except (ValueError,TypeError,AttributeError):
        c.rollback()
        return jsonify({'error':'Invalid product or quantity in offline sale.'}),400
    selected=[]
    for pid,qty in quantities.items():
        product=c.execute('SELECT * FROM products WHERE id=? AND business_id=?',(pid,bid)).fetchone()
        if not product:
            c.rollback()
            return jsonify({'error':'A product in this offline sale no longer exists.','product_id':pid}),409
        if qty>product['quantity']:
            c.rollback()
            return jsonify({'error':f"Not enough server stock for {product['name']}. Available: {product['quantity']}; requested: {qty}.",'product_id':pid,'available':product['quantity'],'requested':qty}),409
        selected.append((product,qty))
    transaction_ref=uuid.uuid4().hex[:12].upper(); first_sale_id=None
    try:
        for product,qty in selected:
            revenue=product['selling_price']*qty; cost=product['buying_price']*qty
            c.execute('''INSERT INTO sales(business_id,product_id,product_name,quantity,buying_price,selling_price,total_revenue,total_cost,profit,cashier_user_id,payment_method,transaction_ref)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',(bid,product['id'],product['name'],qty,product['buying_price'],product['selling_price'],revenue,cost,revenue-cost,g.user['id'],payment_method,transaction_ref))
            if first_sale_id is None: first_sale_id=c.execute('SELECT last_insert_rowid()').fetchone()[0]
            c.execute('UPDATE products SET quantity=quantity-? WHERE id=? AND business_id=?',(qty,product['id'],bid))
        c.execute('INSERT INTO offline_sale_sync(business_id,client_sale_id,transaction_ref,first_sale_id) VALUES(?,?,?,?)',(bid,client_sale_id,transaction_ref,first_sale_id))
        c.commit()
    except (sqlite3.IntegrityError, psycopg2.IntegrityError if psycopg2 else sqlite3.IntegrityError):
        c.rollback()
        existing=c.execute('SELECT transaction_ref,first_sale_id FROM offline_sale_sync WHERE business_id=? AND client_sale_id=?',(bid,client_sale_id)).fetchone()
        if existing: return jsonify({'ok':True,'duplicate':True,'transaction_ref':existing['transaction_ref'],'first_sale_id':existing['first_sale_id']}),200
        raise
    except Exception:
        c.rollback(); raise
    updated=c.execute('SELECT id,name,selling_price,buying_price,quantity FROM products WHERE business_id=? ORDER BY name',(bid,)).fetchall()
    return jsonify({'ok':True,'transaction_ref':transaction_ref,'first_sale_id':first_sale_id,
        'products':[{'id':p['id'],'name':p['name'],'price':p['selling_price'],'cost':p['buying_price'],'stock':p['quantity']} for p in updated]})

@app.route('/service-worker.js')
def service_worker():
    response=send_from_directory(app.static_folder,'service-worker.js',mimetype='application/javascript')
    response.headers['Service-Worker-Allowed']='/'; response.headers['Cache-Control']='no-cache'
    return response

@app.route('/sales-history')
@login_required
def sales_history():
    c=db(); bid=tenant_id(); rows=c.execute('''SELECT s.*,u.full_name AS cashier_name FROM sales s
        LEFT JOIN users u ON u.id=s.cashier_user_id AND u.business_id=s.business_id
        WHERE s.business_id=? ORDER BY s.id DESC''',(bid,)).fetchall()
    totals=c.execute('SELECT COALESCE(SUM(total_revenue),0) revenue,COALESCE(SUM(profit),0) profit,COALESCE(SUM(quantity),0) units FROM sales WHERE business_id=?',(bid,)).fetchone()
    return render_template('sales_history.html',sales=rows,totals=totals)

@app.route('/receipt/<int:sale_id>')
@login_required
def receipt(sale_id):
    c=db(); bid=tenant_id()
    sale=c.execute('SELECT * FROM sales WHERE id=? AND business_id=?',(sale_id,bid)).fetchone()
    if not sale:
        flash('Receipt not found.','error'); return redirect(url_for('sales_history'))
    if sale['transaction_ref']:
        items=c.execute('''SELECT * FROM sales WHERE business_id=? AND transaction_ref=? ORDER BY id''',(bid,sale['transaction_ref'])).fetchall()
    else:
        items=[sale]
    business=c.execute('SELECT name,phone,location FROM businesses WHERE id=?',(bid,)).fetchone()
    cashier=c.execute('SELECT full_name FROM users WHERE id=? AND business_id=?',(sale['cashier_user_id'],bid)).fetchone() if sale['cashier_user_id'] else None
    totals={'quantity':sum(x['quantity'] for x in items),'amount':sum(x['total_revenue'] for x in items)}
    return render_template('receipt.html',business=business,items=items,sale=sale,cashier=cashier,totals=totals)

@app.route('/reports')
@login_required
def reports():
    today=date.today(); start=request.args.get('start',(today-timedelta(days=30)).isoformat()); end=request.args.get('end',today.isoformat())
    try:
        if date.fromisoformat(start)>date.fromisoformat(end): raise ValueError
    except ValueError: flash('Choose a valid date range.','error'); return redirect(url_for('reports'))
    try: annual_year=int(request.args.get('year',today.year))
    except (TypeError,ValueError): annual_year=today.year
    if annual_year<2000 or annual_year>2100: annual_year=today.year
    bid=tenant_id(); c=db()
    summary=c.execute('''SELECT COUNT(*) transactions,COALESCE(SUM(quantity),0) units,COALESCE(SUM(total_revenue),0) revenue,COALESCE(SUM(total_cost),0) cost,COALESCE(SUM(profit),0) profit FROM sales WHERE business_id=? AND date(sale_date) BETWEEN ? AND ?''',(bid,start,end)).fetchone()
    today_summary=c.execute('''SELECT COUNT(*) transactions,COALESCE(SUM(quantity),0) units,COALESCE(SUM(total_revenue),0) revenue,COALESCE(SUM(profit),0) profit FROM sales WHERE business_id=? AND date(sale_date)=date('now','localtime')''',(bid,)).fetchone()
    month_start=today.replace(day=1).isoformat()
    monthly_summary=c.execute('''SELECT COUNT(*) transactions,COALESCE(SUM(quantity),0) units,COALESCE(SUM(total_revenue),0) revenue,COALESCE(SUM(profit),0) profit FROM sales WHERE business_id=? AND date(sale_date) BETWEEN ? AND date('now','localtime')''',(bid,month_start)).fetchone()
    rows=c.execute('SELECT * FROM sales WHERE business_id=? AND date(sale_date) BETWEEN ? AND ? ORDER BY id DESC',(bid,start,end)).fetchall()
    best=c.execute('''SELECT product_name,SUM(quantity) units,SUM(total_revenue) revenue,SUM(profit) profit FROM sales WHERE business_id=? AND date(sale_date) BETWEEN ? AND ? GROUP BY product_name ORDER BY units DESC LIMIT 5''',(bid,start,end)).fetchall()
    year_start=f'{annual_year}-01-01'; year_end=f'{annual_year}-12-31'
    annual_summary=c.execute('''SELECT COUNT(*) transactions,COALESCE(SUM(quantity),0) units,COALESCE(SUM(total_revenue),0) revenue,COALESCE(SUM(total_cost),0) cost,COALESCE(SUM(profit),0) profit FROM sales WHERE business_id=? AND date(sale_date) BETWEEN ? AND ?''',(bid,year_start,year_end)).fetchone()
    annual_month_rows=c.execute('''SELECT CAST(strftime('%m',sale_date) AS INTEGER) AS "month",COUNT(*) transactions,COALESCE(SUM(quantity),0) units,COALESCE(SUM(total_revenue),0) revenue,COALESCE(SUM(profit),0) profit FROM sales WHERE business_id=? AND date(sale_date) BETWEEN ? AND ? GROUP BY strftime('%m',sale_date) ORDER BY month''',(bid,year_start,year_end)).fetchall()
    month_lookup={r['month']:r for r in annual_month_rows}
    annual_months=[{'month':date(2000,m,1).strftime('%B'),'transactions':month_lookup[m]['transactions'] if m in month_lookup else 0,'units':month_lookup[m]['units'] if m in month_lookup else 0,'revenue':month_lookup[m]['revenue'] if m in month_lookup else 0,'profit':month_lookup[m]['profit'] if m in month_lookup else 0} for m in range(1,13)]
    return render_template('reports.html',summary=summary,today_summary=today_summary,monthly_summary=monthly_summary,sales=rows,best_sellers=best,start_date=start,end_date=end,annual_summary=annual_summary,annual_months=annual_months,annual_year=annual_year,year_options=range(today.year-5,today.year+2))

@app.route('/settings',methods=['GET','POST'])
@owner_required
def settings():
    c=db(); bid=tenant_id()
    if request.method=='POST':
        name=request.form.get('name','').strip(); phone=request.form.get('phone','').strip(); location=request.form.get('location','').strip()
        if not name: flash('Business name is required.','error')
        else: c.execute('UPDATE businesses SET name=?,phone=?,location=? WHERE id=?',(name,phone,location,bid)); c.commit(); flash('Business profile updated.','success'); return redirect(url_for('settings'))
    business=c.execute('SELECT * FROM businesses WHERE id=?',(bid,)).fetchone()
    staff=c.execute('SELECT id,full_name,email,role,created_at FROM users WHERE business_id=? ORDER BY id',(bid,)).fetchall()
    return render_template('settings.html',business=business,staff=staff)

@app.route('/staff/add',methods=['POST'])
@owner_required
def add_staff():
    name=request.form.get('full_name','').strip(); email=request.form.get('email','').strip().lower(); password=request.form.get('password','')
    if not name or not email or len(password)<8: flash('Enter staff name, email and a password of at least 8 characters.','error')
    else:
        try: db().execute('INSERT INTO users(business_id,full_name,email,password_hash,role) VALUES(?,?,?,?,?)',(tenant_id(),name,email,generate_password_hash(password),'staff')); db().commit(); flash('Staff account created.','success')
        except (sqlite3.IntegrityError, psycopg2.IntegrityError if psycopg2 else sqlite3.IntegrityError): db().rollback(); flash('That email is already in use.','error')
    return redirect(url_for('settings'))

@app.route('/platform-admin',methods=['GET','POST'])
def platform_admin():
    # Protect this page with a separately configured admin password.
    admin_password=os.environ.get('PLATFORM_ADMIN_PASSWORD')
    if not admin_password: return 'Platform admin is disabled. Set PLATFORM_ADMIN_PASSWORD in your environment.', 403
    if request.method=='POST':
        if request.form.get('password')==admin_password: session['platform_admin']=True
        else: flash('Incorrect admin password.','error')
    if not session.get('platform_admin'): return render_template('platform_login.html')
    c=db()
    businesses=c.execute('''SELECT b.*,COUNT(DISTINCT u.id) users,COUNT(DISTINCT p.id) products FROM businesses b LEFT JOIN users u ON u.business_id=b.id LEFT JOIN products p ON p.business_id=b.id GROUP BY b.id ORDER BY b.created_at DESC''').fetchall()
    metrics=c.execute('''SELECT COUNT(*) businesses,
        COALESCE(SUM(CASE WHEN status='active' THEN 1 ELSE 0 END),0) active,
        COALESCE(SUM(CASE WHEN status!='active' THEN 1 ELSE 0 END),0) suspended FROM businesses''').fetchone()
    users_count=c.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    products_count=c.execute('SELECT COUNT(*) FROM products').fetchone()[0]
    sales_summary=c.execute('SELECT COALESCE(SUM(total_revenue),0) revenue,COALESCE(SUM(profit),0) profit,COUNT(*) transactions FROM sales').fetchone()
    current_month_revenue=c.execute("SELECT COALESCE(SUM(total_revenue),0) FROM sales WHERE strftime('%Y-%m',sale_date)=strftime('%Y-%m','now','localtime')").fetchone()[0]
    monthly_sales=c.execute('''SELECT strftime('%Y-%m',sale_date) AS "month",COALESCE(SUM(total_revenue),0) revenue FROM sales
        WHERE date(sale_date)>=date('now','-5 months') GROUP BY strftime('%Y-%m',sale_date) ORDER BY month''').fetchall()
    return render_template('platform_admin.html',businesses=businesses,metrics=metrics,users_count=users_count,products_count=products_count,sales_summary=sales_summary,current_month_revenue=current_month_revenue,monthly_sales=monthly_sales)

@app.route('/platform-admin/business/<int:bid>/toggle',methods=['POST'])
def toggle_business(bid):
    if not session.get('platform_admin'): return redirect(url_for('platform_admin'))
    c=db(); b=c.execute('SELECT status FROM businesses WHERE id=?',(bid,)).fetchone()
    if b: c.execute('UPDATE businesses SET status=? WHERE id=?',('suspended' if b['status']=='active' else 'active',bid)); c.commit()
    return redirect(url_for('platform_admin'))

with app.app_context():
    init_db()


if __name__ == '__main__':
    from waitress import serve

    port = int(os.environ.get('PORT', 5000))

    serve(app, host='0.0.0.0', port=port)
