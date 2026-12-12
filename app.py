"""Aurelia & Bean: Flask + SQLite backend."""
import os, re, json, secrets, sqlite3
from contextlib import closing
from datetime import date, datetime
from flask import Flask, jsonify, request, render_template
from flask_cors import CORS

app = Flask(__name__,template_folder="templates")
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
CORS(app, resources={r"/api/menu": {"origins": "*"}})  # only the menu is public cross-origin
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cafe.db")
ZONES = ("Velvet Lounge", "Window Atelier", "Garden Terrace", "Roastery Counter")
SLOTS = ("08:00", "09:30", "11:00", "13:00", "15:00", "18:00", "20:00", "22:00")

C, B, P, E = "Signature Coffees", "Artisanal Breakfast", "Luxury Cakes & Patisserie", "Cold Brews & Elixirs"
SEED = [
 (C,"Gold-Leaf Velvet Cortado",850,"Double ristretto, silk milk, edible 24K leaf.","1485808191679-5f86510681a2"),
 (C,"Single-Origin Ethiopian Pour-Over",900,"Yirgacheffe with jasmine, bergamot and apricot.","1447933601403-0c6688de566e"),
 (C,"Smoked Vanilla Espresso Martini (Zero-Proof)",1400,"Cold espresso and smoked vanilla, shaken to a crema.","1545438102-799c3991ffb2"),
 (C,"Rose & Cardamom Turkish Latte",950,"Cardamom-brewed coffee, rose milk, petals.","1541167760496-1628856ab772"),
 (B,"Truffle Scrambled Eggs on Brioche",1850,"Slow-folded eggs, black truffle, toasted brioche.","1525351484163-7529414344d8"),
 (B,"Smashed Avocado & Poached Egg Tartine",1600,"Sourdough, lime, chilli, soft-poached egg.","1541519227354-08fa5d50c44d"),
 (B,"Caramelized Fig & Mascarpone French Toast",1750,"Brioche, burnt-sugar figs, whipped mascarpone.","1484723091739-30a097e8f929"),
 (B,"Shakshuka Royale",1700,"Eggs in spiced tomato, feta, warm flatbread.","1590412200988-a436970781fa"),
 (P,"24K Gold Dark Chocolate Ganache Torte",1500,"70% cacao ganache under gold leaf.","1578985545062-69928b1d9587"),
 (P,"Pistachio Rose Baklava Cheesecake",1400,"Crisp filo, pistachio cream, rose syrup.","1533134242443-d4fd215305ad"),
 (P,"Burnt Basque Vanilla Bean Cheesecake",1300,"Scorched top, molten vanilla centre.","1508737027454-e6454ef45afd"),
 (P,"Flaky Almond & Hazelnut Croissant",750,"Three-day lamination, praline filling.","1555507036-ab1f4038808a"),
 (E,"Midnight Cold Brew",800,"Steeped 18 hours, notes of cocoa.","1461023058943-07fcbe16d735"),
 (E,"Salted Honey Iced Latte",900,"Wildflower honey, sea salt, cold milk.","1517701550927-30cf4ba1dba5"),
 (E,"Saffron Citrus Elixir",950,"Saffron, blood orange, sparkling water.","1513558161293-cdaf765ed2fd"),
]

def db():
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    with closing(db()) as con, con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS menu_items(id INTEGER PRIMARY KEY, category TEXT, name TEXT UNIQUE,
          price INTEGER, description TEXT, image TEXT);
        CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, receipt TEXT UNIQUE, name TEXT, email TEXT,
          phone TEXT, notes TEXT, items TEXT, total INTEGER, created TEXT);
        CREATE TABLE IF NOT EXISTS reservations(id INTEGER PRIMARY KEY, code TEXT UNIQUE, name TEXT, email TEXT,
          phone TEXT, date TEXT, time TEXT, guests INTEGER, zone TEXT, created TEXT);
        CREATE TABLE IF NOT EXISTS newsletter_subscribers(id INTEGER PRIMARY KEY, email TEXT UNIQUE, created TEXT);
        """)
        con.executemany("INSERT OR IGNORE INTO menu_items(category,name,price,description,image) VALUES(?,?,?,?,?)",
            [(c, n, p, d, f"https://images.unsplash.com/photo-{i}?auto=format&fit=crop&w=800&q=75")
             for c, n, p, d, i in SEED])

def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}

def text(d, key, limit=100):
    return str(d.get(key) or "").strip()[:limit]

def valid_email(e):
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e))

def customer(d):
    name, email, phone = text(d, "name"), text(d, "email").lower(), text(d, "phone", 30)
    if len(name) < 2: raise ValueError("Enter your name.")
    if not valid_email(email): raise ValueError("Enter a valid email address.")
    if not re.fullmatch(r"\+?[\d\s()-]{7,20}", phone): raise ValueError("Enter a valid phone number.")
    return name, email, phone

def now():
    return datetime.now().isoformat(timespec="seconds")

@app.errorhandler(ValueError)
def bad_request(err):
    return jsonify(error=str(err)), 400

@app.get("/")
def home():
    return render_template("index.html")

@app.get("/api/menu")
def menu():
    cat = request.args.get("category")
    with closing(db()) as con:
        rows = con.execute("SELECT * FROM menu_items WHERE ? IS NULL OR category=? ORDER BY id", (cat, cat))
        return jsonify(items=[dict(r) for r in rows])

@app.post("/api/orders")
def create_order():
    d = body()
    name, email, phone = customer(d)
    cart = d.get("items")
    if not isinstance(cart, list) or not 0 < len(cart) <= 30: raise ValueError("Your bag is empty or too large.")
    lines, total = [], 0
    with closing(db()) as con, con:
        for entry in cart:
            if not isinstance(entry, dict): raise ValueError("Invalid bag item.")
            item_id, qty = entry.get("id"), entry.get("qty")
            if type(item_id) is not int or type(qty) is not int or not (0 < item_id < 10**9 and 0 < qty <= 20):
                raise ValueError("Each quantity must be 1 to 20.")
            row = con.execute("SELECT name, price FROM menu_items WHERE id=?", (item_id,)).fetchone()
            if not row: raise ValueError("An item is no longer on the menu.")
            lines.append({"name": row["name"], "qty": qty, "price": row["price"]})
            total += row["price"] * qty  # prices always come from the database
        receipt = "AB-" + secrets.token_hex(4).upper()
        con.execute("INSERT INTO orders(receipt,name,email,phone,notes,items,total,created) VALUES(?,?,?,?,?,?,?,?)",
                    (receipt, name, email, phone, text(d, "notes", 300), json.dumps(lines), total, now()))
    return jsonify(receipt=receipt, items=lines, total=total), 201

@app.post("/api/reservations")
def reserve():
    d = body()
    name, email, phone = customer(d)
    day, time, zone = text(d, "date", 10), text(d, "time", 5), text(d, "zone", 40)
    try:
        when, guests = datetime.strptime(f"{day} {time}", "%Y-%m-%d %H:%M"), int(d.get("guests"))
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Choose a date, time and number of guests.")
    if when < datetime.now() or (when.date() - date.today()).days > 90:
        raise ValueError("Choose a future time within the next 90 days.")
    if time not in SLOTS or zone not in ZONES or not 1 <= guests <= 8:
        raise ValueError("Choose a listed time and zone, for 1 to 8 guests.")
    code = "TABLE-" + secrets.token_hex(3).upper()
    with closing(db()) as con, con:
        con.execute("INSERT INTO reservations(code,name,email,phone,date,time,guests,zone,created) VALUES(?,?,?,?,?,?,?,?,?)",
                    (code, name, email, phone, day, time, guests, zone, now()))
    return jsonify(code=code, name=name, date=day, time=time, guests=guests, zone=zone), 201

@app.post("/api/newsletter")
def newsletter():
    email = text(body(), "email").lower()
    if not valid_email(email): raise ValueError("Enter a valid email address.")
    with closing(db()) as con, con:
        added = con.execute("INSERT OR IGNORE INTO newsletter_subscribers(email,created) VALUES(?,?)",
                            (email, now())).rowcount
    return jsonify(message="You're on the list." if added else "You're already subscribed."), 201 if added else 200

@app.get("/api/admin/dashboard")
def dashboard():
 
    key = os.environ.get("ADMIN_KEY")
    if key:
        allowed = secrets.compare_digest(request.headers.get("X-Admin-Key", "").encode(), key.encode())
    else:
        allowed = (request.remote_addr in ("127.0.0.1", "::1")
                   and request.host.split(":")[0] in ("127.0.0.1", "localhost")
                   and "X-Forwarded-For" not in request.headers)
    if not allowed: return jsonify(error="Owner key required."), 401
    with closing(db()) as con:
        get = lambda t: [dict(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY id DESC LIMIT 20")]
        return jsonify(orders=get("orders"), reservations=get("reservations"))

init_db()

if __name__ == "__main__":
    print("\n  Aurelia & Bean\n  Server running at http://127.0.0.1:5000\n  Press Ctrl+C to stop\n")
    app.run(host="127.0.0.1", port=5000, debug=False)