"""
Generates sql/08_bulk_data.sql: a large, varied CARE dataset for the demo.

    python tools/generate_bulk_data.py        (same seed -> same data every time)

It only ADDS rows after the Part 1 data (new ports, ships, rooms, trips 21+,
groups 26+ ...). Part 1 trips 1-20 are not touched, so the hand-made demo
stories in 09_demo_stories.sql and the tests still work.

Every business rule is checked here before the SQL is written:
age rules for packages, beds vs passengers, no room booked twice, a ship never
sails two trips at once, payments never exceed the cost, and column sizes.
"""
import random, datetime as dt, json, os, re
from collections import defaultdict

random.seed(6083)
D = dt.date
TODAY = D(2026, 12, 4)                    # data is "as of" this day
OUT = os.path.join(os.path.dirname(__file__), '..', 'sql', '08_bulk_data.sql')
GUIDE = os.path.join(os.path.dirname(__file__), 'showcase.json')

def dts(x): return x.strftime('%Y-%m-%d %H:%M:%S')
def ds(x): return x.strftime('%Y-%m-%d')
def money(x): return round(x + 1e-9, 2)

# ---------------------------------------------------------------- reference data
TYPES = {  # id: (name, beds, base price per night)
    1: ('The Haven Suite', 6, 520), 2: ('Club Balcony Suite', 4, 360), 3: ('Family Large Balcony', 4, 290),
    4: ('Family Balcony', 4, 230), 5: ('Oceanview Window', 2, 160), 6: ('Inside Stateroom', 2, 115),
    7: ('Studio Stateroom', 1, 105), 8: ('Spa Balcony Stateroom', 2, 245), 9: ('Accessible Oceanview', 2, 170),
    10: ('Solo Inside Studio', 1, 95)}
TYPE_MIX = {1: 2, 2: 4, 3: 4, 4: 8, 5: 10, 6: 14, 7: 3, 8: 6, 9: 3, 10: 4}

PACKAGES = {  # id: (name, price, basis, min_age)
    1: ('Water and Non-Alcoholic', 40, 'PER_NIGHT', 6), 2: ('Unlimited Bar', 80, 'PER_NIGHT', 21),
    3: ('Internet 200 Minutes 100 GB', 150, 'PER_TRIP', 6), 4: ('Unlimited Internet', 250, 'PER_TRIP', 6),
    5: ('Specialty Dining', 60, 'PER_NIGHT', 6), 6: ('Spa Retreat', 199, 'PER_TRIP', 18),
    7: ('Shore Excursion Bundle', 175, 'PER_TRIP', 6), 8: ('Photo Memories', 99, 'PER_TRIP', 6),
    9: ('Fitness Class Pass', 89, 'PER_TRIP', 16), 10: ('Laundry Service', 15, 'PER_NIGHT', 6)}

NEW_PORTS = [  # id, name, street, city, state, country, postal, airport, parking
    (15, 'Port of Los Angeles', '100 Swinford St', 'San Pedro', 'California', 'USA', '90731', 'Los Angeles International Airport', 2500),
    (16, 'Puerto Vallarta Cruise Terminal', 'Blvd Francisco Medina Ascencio 1', 'Puerto Vallarta', 'Jalisco', 'Mexico', '48333', 'Puerto Vallarta International Airport', 300),
    (17, 'Ketchikan Berth 3', '76 Front St', 'Ketchikan', 'Alaska', 'USA', '99901', 'Ketchikan International Airport', 80),
    (18, 'Skagway Railroad Dock', '1 Broadway', 'Skagway', 'Alaska', 'USA', '99840', 'Juneau International Airport', 60),
    (19, 'Port of Barcelona', 'Moll Adossat', 'Barcelona', 'Catalonia', 'Spain', '08039', 'Barcelona-El Prat Airport', 2000),
    (20, 'Civitavecchia Cruise Port', 'Largo della Pace', 'Civitavecchia', 'Lazio', 'Italy', '00053', 'Rome Fiumicino Airport', 1500),
    (21, 'Port of Marseille', 'Chemin du Littoral', 'Marseille', 'Provence', 'France', '13015', 'Marseille Provence Airport', 900),
    (22, 'Naples Stazione Marittima', 'Molo Angioino', 'Naples', 'Campania', 'Italy', '80133', 'Naples International Airport', 400),
    (23, 'Port of Piraeus', 'Akti Miaouli 10', 'Piraeus', 'Attica', 'Greece', '18538', 'Athens International Airport', 1200),
    (24, 'Kings Wharf', '2 Kings Wharf Rd', 'Sandys', None, 'Bermuda', 'MA 01', 'L.F. Wade International Airport', 150),
    (25, 'Costa Maya Port', 'Carretera Majahual Km 1', 'Mahahual', 'Quintana Roo', 'Mexico', '77940', 'Chetumal International Airport', 200),
    (26, 'Mahogany Bay', 'Dixon Cove', 'Roatan', 'Bay Islands', 'Honduras', '34101', 'Juan Manuel Galvez International Airport', 150),
]
REGIONS = {
    'Caribbean': dict(homes=[1, 2, 3, 5], stops=[8, 9, 10, 11, 25, 26],
                      names=['Caribbean Escape', 'Island Hopper', 'Sun and Sand', 'Tropical Getaway', 'Reef and Rum', 'Bahamas Breeze', 'Coral Coast Cruise']),
    'Bermuda':   dict(homes=[4], stops=[24, 9, 10],
                      names=['New York to Bermuda', 'Bermuda Pink Sands', 'Atlantic Islands']),
    'Alaska':    dict(homes=[6, 7], stops=[14, 17, 18],
                      names=['Alaska Glacier Explorer', 'Inside Passage', 'Northern Wilderness', 'Totems and Glaciers']),
    'Mexico':    dict(homes=[15], stops=[12, 13, 16],
                      names=['Mexican Riviera', 'Baja Sunset', 'Pacific Fiesta']),
    'Med':       dict(homes=[19, 20], stops=[21, 22, 23, 19, 20],
                      names=['Mediterranean Classics', 'Roman Holiday at Sea', 'Greek Isles and Rome', 'Riviera Romance']),
}
NEW_SHIPS = [(11, 'CARE Meridian', 16), (12, 'CARE Solstice', 15), (13, 'CARE Tradewind', 14),
             (14, 'CARE Pacifica', 14), (15, 'CARE Northstar', 15), (16, 'CARE Celeste', 18)]
SHIP_REGION = {1: 'Caribbean', 2: 'Caribbean', 3: 'Alaska', 4: 'Bermuda', 5: 'Caribbean', 6: 'Alaska',
               7: 'Alaska', 8: 'Caribbean', 9: 'Caribbean', 10: 'Caribbean', 11: 'Med', 12: 'Med',
               13: 'Caribbean', 14: 'Mexico', 15: 'Alaska', 16: 'Caribbean'}
SHIP_DECKS = {1: 12, 2: 13, 3: 14, 4: 15, 5: 12, 6: 13, 7: 14, 8: 15, 9: 12, 10: 13, 11: 16, 12: 15, 13: 14, 14: 14, 15: 15, 16: 18}
SHIP_ROOMS = {s: random.randint(34, 52) for s in range(1, 17)}
SHIP_ROOMS[16] = 70          # flagship
PART1_TRIPS = {}             # ship -> list of (start, end) from 02_sample_data.sql
PART1_EMAILS = set()

NATIONS = {  # nationality: (country, phone cc, cities[(city, state, postal)], first names, last names)
    'American': ('USA', '+1', [('New York', 'New York', '10011'), ('Chicago', 'Illinois', '60614'), ('Houston', 'Texas', '77002'), ('Miami', 'Florida', '33130'), ('Seattle', 'Washington', '98101'), ('Denver', 'Colorado', '80202'), ('Atlanta', 'Georgia', '30303'), ('Boston', 'Massachusetts', '02116'), ('Phoenix', 'Arizona', '85004'), ('San Diego', 'California', '92101')],
                 ['James', 'Mary', 'Michael', 'Jennifer', 'David', 'Linda', 'Chris', 'Ashley', 'Brian', 'Megan', 'Tyler', 'Hannah', 'Jamal', 'Keisha', 'Carlos', 'Maria', 'Kevin', 'Grace'],
                 ['Smith', 'Johnson', 'Williams', 'Brown', 'Jones', 'Miller', 'Davis', 'Wilson', 'Moore', 'Taylor', 'Jackson', 'Harris', 'Martin', 'Thompson', 'Robinson', 'Walker']),
    'Canadian': ('Canada', '+1', [('Toronto', 'Ontario', 'M5V 2T6'), ('Vancouver', 'British Columbia', 'V6B 1A1'), ('Montreal', 'Quebec', 'H2Y 1C6'), ('Calgary', 'Alberta', 'T2P 1J9')],
                 ['Liam', 'Olivia', 'Noah', 'Emma', 'Ethan', 'Chloe', 'Owen', 'Avery'], ['Tremblay', 'Roy', 'Gagnon', 'MacDonald', 'Campbell', 'Stewart', 'Fraser', 'Leblanc']),
    'British':  ('United Kingdom', '+44', [('London', None, 'SW1A 1AA'), ('Manchester', None, 'M1 1AE'), ('Edinburgh', None, 'EH1 1YZ'), ('Bristol', None, 'BS1 4DJ')],
                 ['Oliver', 'Amelia', 'Harry', 'Isla', 'George', 'Poppy', 'Jack', 'Freya'], ['Clarke', 'Evans', 'Hughes', 'Wright', 'Hall', 'Wood', 'Turner', 'Price']),
    'Indian':   ('India', '+91', [('Mumbai', 'Maharashtra', '400001'), ('Pune', 'Maharashtra', '411001'), ('Bengaluru', 'Karnataka', '560001'), ('Delhi', 'Delhi', '110001'), ('Chennai', 'Tamil Nadu', '600001')],
                 ['Aarav', 'Ananya', 'Vihaan', 'Diya', 'Arjun', 'Saanvi', 'Rohan', 'Isha', 'Kabir', 'Meera'], ['Sharma', 'Patel', 'Iyer', 'Reddy', 'Kulkarni', 'Deshpande', 'Nair', 'Gupta', 'Joshi', 'Menon']),
    'Mexican':  ('Mexico', '+52', [('Mexico City', 'CDMX', '06600'), ('Guadalajara', 'Jalisco', '44100'), ('Monterrey', 'Nuevo Leon', '64000')],
                 ['Santiago', 'Valentina', 'Mateo', 'Camila', 'Diego', 'Lucia', 'Emiliano', 'Regina'], ['Hernandez', 'Garcia', 'Martinez', 'Lopez', 'Gonzalez', 'Ramirez', 'Flores', 'Cruz']),
    'Brazilian':('Brazil', '+55', [('Sao Paulo', 'SP', '01310-100'), ('Rio de Janeiro', 'RJ', '20040-002')],
                 ['Gabriel', 'Beatriz', 'Lucas', 'Julia', 'Pedro', 'Larissa'], ['Silva', 'Santos', 'Oliveira', 'Souza', 'Costa', 'Pereira']),
    'German':   ('Germany', '+49', [('Berlin', 'Berlin', '10115'), ('Munich', 'Bavaria', '80331'), ('Hamburg', 'Hamburg', '20095')],
                 ['Lukas', 'Mia', 'Leon', 'Hannah', 'Felix', 'Lena'], ['Mueller', 'Schmidt', 'Schneider', 'Fischer', 'Weber', 'Wagner']),
    'French':   ('France', '+33', [('Paris', None, '75001'), ('Lyon', None, '69002'), ('Nice', None, '06000')],
                 ['Louis', 'Jade', 'Hugo', 'Louise', 'Arthur', 'Alice'], ['Martin', 'Bernard', 'Dubois', 'Moreau', 'Laurent', 'Girard']),
    'Italian':  ('Italy', '+39', [('Rome', 'Lazio', '00184'), ('Milan', 'Lombardy', '20121'), ('Florence', 'Tuscany', '50122')],
                 ['Leonardo', 'Sofia', 'Francesco', 'Giulia', 'Alessandro', 'Aurora'], ['Rossi', 'Russo', 'Ferrari', 'Esposito', 'Bianchi', 'Romano']),
    'Spanish':  ('Spain', '+34', [('Madrid', 'Madrid', '28013'), ('Barcelona', 'Catalonia', '08002'), ('Valencia', 'Valencia', '46002')],
                 ['Hugo', 'Lucia', 'Martin', 'Paula', 'Daniel', 'Sara'], ['Garcia', 'Fernandez', 'Lopez', 'Sanchez', 'Perez', 'Navarro']),
    'Japanese': ('Japan', '+81', [('Tokyo', 'Tokyo', '100-0001'), ('Osaka', 'Osaka', '530-0001')],
                 ['Haruto', 'Yui', 'Sota', 'Hina', 'Ren', 'Sakura'], ['Sato', 'Suzuki', 'Takahashi', 'Tanaka', 'Watanabe', 'Ito']),
    'Chinese':  ('China', '+86', [('Shanghai', 'Shanghai', '200000'), ('Beijing', 'Beijing', '100000')],
                 ['Wei', 'Fang', 'Hao', 'Mei', 'Jun', 'Lan'], ['Wang', 'Li', 'Zhang', 'Liu', 'Chen', 'Yang']),
    'Australian':('Australia', '+61', [('Sydney', 'New South Wales', '2000'), ('Melbourne', 'Victoria', '3000')],
                 ['Jack', 'Charlotte', 'William', 'Matilda', 'Thomas', 'Ruby'], ['Smith', 'Kelly', 'Murphy', 'Ryan', 'Byrne', 'Walsh']),
    'Nigerian': ('Nigeria', '+234', [('Lagos', 'Lagos', '100001'), ('Abuja', 'FCT', '900001')],
                 ['Chinedu', 'Ngozi', 'Tunde', 'Amaka', 'Emeka', 'Folake'], ['Okafor', 'Adeyemi', 'Okonkwo', 'Balogun', 'Eze', 'Nwosu']),
    'Filipino': ('Philippines', '+63', [('Manila', 'Metro Manila', '1000'), ('Cebu City', 'Cebu', '6000')],
                 ['Jose', 'Andrea', 'Miguel', 'Angel', 'Paolo', 'Bea'], ['Santos', 'Reyes', 'Cruz', 'Bautista', 'Garcia', 'Mendoza']),
    'Korean':   ('South Korea', '+82', [('Seoul', 'Seoul', '04524'), ('Busan', 'Busan', '48058')],
                 ['Min-jun', 'Seo-yeon', 'Ji-ho', 'Ha-eun', 'Do-yun', 'Ji-woo'], ['Kim', 'Lee', 'Park', 'Choi', 'Jung', 'Kang']),
    'Irish':    ('Ireland', '+353', [('Dublin', None, 'D02 X285'), ('Cork', None, 'T12 X70A')],
                 ['Conor', 'Aoife', 'Sean', 'Niamh', 'Cian', 'Saoirse'], ['Murphy', 'Kelly', 'OBrien', 'Walsh', 'Byrne', 'Ryan']),
}
NAT_WEIGHTS = {'American': 40, 'Canadian': 8, 'British': 7, 'Indian': 7, 'Mexican': 6, 'Brazilian': 3, 'German': 4,
               'French': 3, 'Italian': 3, 'Spanish': 3, 'Japanese': 3, 'Chinese': 3, 'Australian': 3, 'Nigerian': 2,
               'Filipino': 2, 'Korean': 2, 'Irish': 2}
STREETS = ['Oak St', 'Maple Ave', 'Park Rd', 'High St', 'Lake Dr', 'Hill Rd', 'River Rd', 'Station Rd', 'Church St', 'Market St', 'Elm St', 'Cedar Ln']
DOMAINS = ['gmail.com', 'yahoo.com', 'outlook.com', 'icloud.com', 'hotmail.com', 'proton.me']

NEW_EMPLOYEES = [  # first, last, title, hire, username
    ('Laura', 'Bennett', 'Revenue Manager', '2018-02-12', 'lbennett'), ('Omar', 'Haddad', 'Pricing Analyst', '2022-07-05', 'ohaddad'),
    ('Priyanka', 'Rao', 'Reservations Agent', '2021-03-22', 'prao'), ('Tom', 'Fischer', 'Reservations Agent', '2023-01-09', 'tfischer'),
    ('Grace', 'Kim', 'Reservations Agent', '2024-05-13', 'gkim'), ('Luis', 'Ortega', 'Reservations Agent', '2025-02-03', 'lortega'),
    ('Nadia', 'Petrova', 'Finance Officer', '2019-10-01', 'npetrova'), ('Ben', 'Carter', 'Finance Officer', '2024-08-19', 'bcarter'),
    ('Aisha', 'Bello', 'Guest Services Agent', '2022-11-14', 'abello'), ('Ryan', 'Walsh', 'Guest Services Agent', '2025-06-30', 'rwalsh'),
    ('Mei', 'Lin', 'Fleet Operations Manager', '2017-04-03', 'mlin'), ('Daniel', 'Novak', 'Marketing Manager', '2020-09-28', 'dnovak'),
    ('Sofia', 'Russo', 'Shore Excursions Coordinator', '2023-03-06', 'srusso'), ('Kwame', 'Mensah', 'IT Support Specialist', '2024-01-15', 'kmensah'),
    ('Elena', 'Vasquez', 'Customer Relations Manager', '2016-06-20', 'evasquez')]
PRICERS = ['dchen', 'ohaddad', 'lbennett']
FINANCE = ['npetrova', 'bcarter', 'mgarcia', 'lbennett']

# ---------------------------------------------------------------- read Part 1 facts
def read_part1():
    s = open(os.path.join(os.path.dirname(__file__), '..', 'sql', '02_sample_data.sql')).read()
    for tid, a, b, sp, ep, ship in re.findall(r"\((\d+), (?:'[^']*'|NULL), '([\d\- :]+)', '([\d\- :]+)', (\d+), (\d+), (\d+)\)", s):
        PART1_TRIPS.setdefault(int(ship), []).append((dt.datetime.fromisoformat(a), dt.datetime.fromisoformat(b)))
    PART1_EMAILS.update(e.lower().split('@')[0] for e in re.findall(r"'([\w.]+@[\w.]+)'", s))
read_part1()
assert sum(len(v) for v in PART1_TRIPS.values()) == 20, 'could not read Part 1 trips'

# ---------------------------------------------------------------- staterooms
staterooms = []          # (id, room_no, deck, ship, type, location)
ship_rooms = defaultdict(list)
P1_ROOMS = {}            # existing 40 rooms: 4 per ship, types from 02 file
for sid, rno, deck, ship, typ, loc in re.findall(r"\((\d+), '(\w+)', (\d+), (\d+), (\d+), '(\w+)'\)",
                                                   open(os.path.join(os.path.dirname(__file__), '..', 'sql', '02_sample_data.sql')).read()):
    ship_rooms[int(ship)].append((int(sid), int(typ)))
assert sum(len(v) for v in ship_rooms.values()) == 40
next_room = 41
for ship in range(1, 17):
    have = len(ship_rooms[ship])
    seq = defaultdict(int)
    types = random.choices(list(TYPE_MIX), weights=list(TYPE_MIX.values()), k=SHIP_ROOMS[ship] - have)
    for t in sorted(types):
        deck = {1: SHIP_DECKS[ship] - 1, 2: SHIP_DECKS[ship] - 2, 8: SHIP_DECKS[ship] - 3}.get(t, random.randint(3, SHIP_DECKS[ship] - 3))
        seq[deck] += 1
        rno = f'{deck}{100 + seq[deck]:03d}'
        loc = random.choice(['Forward', 'After', 'Left', 'Right'])
        staterooms.append((next_room, rno, deck, ship, t, loc))
        ship_rooms[ship].append((next_room, t))
        next_room += 1

# ---------------------------------------------------------------- trips
trips = []    # dict
stops = []    # (seq, arr, dep, trip, port)
next_trip = 21

def season_factor(day):
    m = day.month
    if (m == 12 and day.day >= 18) or (m == 1 and day.day <= 3): return 1.35   # holidays
    if m in (6, 7, 8): return 1.2
    if m in (3, 4): return 1.1                                                 # spring break
    if m in (1, 2, 9, 10): return 0.9
    return 1.0

def overlaps(ship, a, b):
    for x, y in PART1_TRIPS.get(ship, []):
        if a < y + dt.timedelta(days=2) and x < b + dt.timedelta(days=2): return True
    return False

def region_for(ship, day):
    r = SHIP_REGION[ship]
    if r == 'Alaska' and day.month not in (5, 6, 7, 8, 9): return 'Mexico'
    if r == 'Med' and day.month in (12, 1, 2): return 'Caribbean'
    return r

FIXED = {  # showcase trips placed on purpose: ship -> list of (start date, nights)
    13: [(D(2026, 12, 12), 7)],      # sailing during the demo week
    16: [(D(2026, 12, 1), 7), (D(2026, 12, 20), 7)],   # sailing "today"; holiday cruise
    2:  [(D(2026, 11, 20), 4)],      # just finished
}

def add_trip(ship, start_day, nights, tag=None):
    global next_trip
    region = region_for(ship, start_day)
    R = REGIONS[region]
    start_port = random.choice(R['homes'])
    end_port = start_port
    if region == 'Alaska' and random.random() < 0.3:
        end_port = 7 if start_port == 6 else 6           # one-way Seattle <-> Vancouver
    if region == 'Med' and random.random() < 0.3:
        end_port = 20 if start_port == 19 else 19
    start = dt.datetime.combine(start_day, dt.time(random.choice([16, 17])))
    end = dt.datetime.combine(start_day + dt.timedelta(days=nights), dt.time(7))
    name = None if random.random() < 0.05 else f'{random.choice(R["names"])}' + (f' {nights}-Night' if random.random() < 0.5 else '')
    if tag == 'holiday': name = 'Holiday Caribbean Celebration'
    t = dict(id=next_trip, name=name, start=start, end=end, start_port=start_port, end_port=end_port,
             ship=ship, nights=nights, region=region, tag=tag)
    trips.append(t)
    pool = [p for p in R['stops'] if p not in (start_port, end_port)]
    k = min(len(pool), max(1, min(nights - 1, random.randint(1, 4))))
    chosen = random.sample(pool, k)
    days = sorted(random.sample(range(1, nights), min(k, nights - 1)))
    for i, (p, d) in enumerate(zip(chosen, days), 1):
        arr = dt.datetime.combine(start_day + dt.timedelta(days=d), dt.time(8))
        stops.append((i, arr, arr.replace(hour=17), next_trip, p))
    next_trip += 1
    return t

for ship in range(1, 17):
    busy = []
    for sd, n in FIXED.get(ship, []):
        busy.append((dt.datetime.combine(sd, dt.time(16)), dt.datetime.combine(sd + dt.timedelta(days=n), dt.time(7)), sd, n))
    day = D(2026, 1, 6) + dt.timedelta(days=random.randint(0, 20))
    while day < D(2028, 12, 10):
        nights = random.choice([3, 4, 4, 5, 5, 7, 7, 7, 7, 10, 12, 14])
        a = dt.datetime.combine(day, dt.time(16)); b = dt.datetime.combine(day + dt.timedelta(days=nights), dt.time(7))
        clash = overlaps(ship, a, b) or any(a < y + dt.timedelta(days=2) and x < b + dt.timedelta(days=2) for x, y, _, _ in busy)
        if not clash:
            busy.append((a, b, day, nights))
        day = day + dt.timedelta(days=nights + random.randint(18, 75))
    for a, b, sd, n in sorted(busy):
        tag = None
        if ship == 16 and sd == D(2026, 12, 20): tag = 'holiday'
        add_trip(ship, sd, n, tag)

trips.sort(key=lambda t: t['start'])
by_id = {t['id']: t for t in trips}

# trip rooms + prices
trip_rooms = {}   # (trip, room) -> [price, group]
for t in trips:
    f = season_factor(t['start'].date()) * (1.15 if t['region'] == 'Med' else 1.0) * (0.92 if t['nights'] >= 10 else 1.0)
    for rid, typ in ship_rooms[t['ship']]:
        trip_rooms[(t['id'], rid)] = [money(TYPES[typ][2] * f * random.uniform(0.92, 1.08)), None]

# ---------------------------------------------------------------- people
used_emails = set(PART1_EMAILS)
def person(nat, age_years, ref_day, gender=None, family=None):
    country, cc, cities, firsts, lasts = NATIONS[nat]
    first = random.choice(firsts)
    last = family['last'] if family else random.choice(lasts)
    birth = ref_day - dt.timedelta(days=int(age_years * 365.25) + random.randint(0, 364))
    g = gender or random.choices(['Male', 'Female', 'Other'], weights=[49, 49, 2])[0]
    return dict(first=first, last=last, birth=birth, gender=g, nat=nat)

def contact(p, nat, adult=True):
    if not adult: return None, None
    while True:
        e = f"{p['first']}.{p['last']}{random.randint(1, 999)}@{random.choice(DOMAINS)}".lower().replace(' ', '').replace('-', '')
        local = e.split('@')[0]       # the login name, so it must be unique too
        if local not in used_emails and len(e) <= 60 and len(local) <= 30: used_emails.add(local); break
    cc = NATIONS[nat][1]
    phone = f'{cc} {random.randint(200, 989)}-{random.randint(200, 989)}-{random.randint(1000, 9999)}'
    return e, phone

def household(nat, ref_day, kind):
    """A party of travellers; 'kind' decides the age spread."""
    country, cc, cities, firsts, lasts = NATIONS[nat]
    city, state, postal = random.choice(cities)
    addr = dict(street=f'{random.randint(1, 9800)} {random.choice(STREETS)}', city=city, state=state, country=country, postal=postal)
    fam = dict(last=random.choice(lasts))
    ppl = []
    if kind == 'Family':
        a1 = random.randint(28, 52)
        ppl.append(person(nat, a1, ref_day, 'Female', fam)); ppl.append(person(nat, a1 + random.randint(-4, 6), ref_day, 'Male', fam))
        for _ in range(random.choices([1, 2, 3, 4], weights=[30, 40, 20, 10])[0]):
            ppl.append(person(nat, random.choice([0, 1, 2, 3, 4, 5, 6, 8, 10, 12, 14, 15, 16, 17]), ref_day, None, fam))
        if random.random() < 0.15:   # grandparents along
            ppl.append(person(nat, random.randint(62, 84), ref_day, 'Female', fam))
            if random.random() < 0.6: ppl.append(person(nat, random.randint(64, 88), ref_day, 'Male', fam))
    elif kind == 'Reunion':
        for _ in range(4): ppl.append(person(nat, random.randint(30, 55), ref_day, None, fam))
        for _ in range(4): ppl.append(person(nat, random.randint(2, 17), ref_day, None, fam))
        ppl.append(person(nat, random.randint(68, 80), ref_day, 'Male', fam)); ppl.append(person(nat, random.randint(66, 78), ref_day, 'Female', fam))
    elif kind == 'Friends':
        band = random.choices(['young', 'college', 'mid', 'retired'], weights=[40, 15, 25, 20])[0]
        lo, hi = dict(young=(21, 32), college=(18, 22), mid=(33, 55), retired=(60, 78))[band]
        for _ in range(random.choices([2, 3, 4, 5, 6], weights=[30, 15, 30, 10, 15])[0]):
            ppl.append(person(nat, random.randint(lo, hi), ref_day))
    else:  # Individual
        ppl.append(person(nat, random.choices([random.randint(22, 40), random.randint(41, 64), random.randint(65, 91)], weights=[45, 35, 20])[0], ref_day))
    return dict(nat=nat, addr=addr, people=ppl)

# ---------------------------------------------------------------- bookings
customers = []     # dict(id, first, last, email, phone, households)
groups = []        # dict(id, type, trip, customer, status)
passengers = []    # dict(id, ..., group)
pp_rows = []       # (purchase_date, passenger, package)
payments = []      # dict(id, date, amount, method, group, status)
pay_hist = []      # dict
price_hist = []
next_group, next_pax, next_pay, next_cust = 26, 65, 46, 26
cust_busy = defaultdict(list)   # customer -> [(start, end)]
showcase = defaultdict(list)

def age_on(birth, day):
    return day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day))

def new_customer(lead, h):
    global next_cust
    e, ph = contact(lead, h['nat'])
    c = dict(id=next_cust, first=lead['first'], last=lead['last'], email=e, phone=ph, hh=h)
    customers.append(c); next_cust += 1
    return c

def pick_rooms(t, h, kind):
    need = sum(1 for p in h['people'] if age_on(p['birth'], t['start'].date()) >= 5) or 1
    free = [(rid, typ) for rid, typ in ship_rooms[t['ship']] if trip_rooms[(t['id'], rid)][1] is None]
    random.shuffle(free)
    pref = {'Individual': [10, 7, 6, 5, 9], 'Family': [3, 4, 1, 2], 'Friends': [5, 6, 8, 2, 4, 9], 'Reunion': [1, 3, 4, 2]}[kind]
    free.sort(key=lambda x: pref.index(x[1]) if x[1] in pref else 99)
    chosen, beds = [], 0
    for rid, typ in free:
        if beds >= need: break
        if kind == 'Individual' and len(chosen) == 1: break
        chosen.append((rid, typ)); beds += TYPES[typ][1]
        if len(chosen) >= (4 if kind == 'Reunion' else 3): break
    return chosen if beds >= need else None

def cost_of(g):
    t = by_id[g['trip']]
    rooms = sum(p for (tid, rid), (p, gid) in trip_rooms.items() if gid == g['id']) if False else g['_nightly']
    pk = sum(PACKAGES[k][1] * (t['nights'] if PACKAGES[k][2] == 'PER_NIGHT' else 1) for k in g['_pkgs'])
    return money(rooms * t['nights'] + pk)

METHODS = ['Credit Card'] * 6 + ['Debit Card'] * 2 + ['PayPal'] * 2 + ['Bank Transfer']

def rand_day(a, b):
    if b < a: b = a
    return a + dt.timedelta(days=random.randint(0, (b - a).days))

def book(t, kind, customer=None, h=None, status_hint=None):
    global next_group, next_pax, next_pay
    start = t['start'].date()
    gtype = 'Family' if kind == 'Reunion' else kind
    if h is None:
        nat = random.choices(list(NAT_WEIGHTS), weights=list(NAT_WEIGHTS.values()))[0]
        if t['region'] == 'Med' and random.random() < 0.5: nat = random.choice(['Italian', 'Spanish', 'French', 'German', 'British'])
        h = household(nat, start, kind)
    rooms = pick_rooms(t, h, kind)
    if not rooms: return None
    if customer is None:
        customer = new_customer(h['people'][0], h)
    if any(a < t['end'] and t['start'] < b for a, b in cust_busy[customer['id']]): return None
    cust_busy[customer['id']].append((t['start'], t['end']))
    g = dict(id=next_group, type=gtype, trip=t['id'], customer=customer['id'], status='ACTIVE', _pkgs=[], _nightly=0, kind=kind)
    next_group += 1
    for rid, typ in rooms:
        trip_rooms[(t['id'], rid)][1] = g['id']
        g['_nightly'] += trip_rooms[(t['id'], rid)][0]
    g['_rooms'] = rooms
    booked_on = rand_day(min(start - dt.timedelta(days=300), TODAY - dt.timedelta(days=240)), min(TODAY, start - dt.timedelta(days=5)))
    g['booked_on'] = booked_on
    for i, p in enumerate(h['people']):
        age = age_on(p['birth'], start)
        adult = age >= 18 and (i == 0 or random.random() < 0.7)
        if i == 0:
            email, phone = customer['email'], customer['phone']
        else:   # same companion keeps the same contact details on every trip
            if '_contact' not in p: p['_contact'] = contact(p, h['nat'], adult)
            email, phone = p['_contact']
        pax = dict(id=next_pax, first=p['first'], last=p['last'], birth=p['birth'], gender=p['gender'], nat=p['nat'],
                   email=email, phone=phone, group=g['id'], **h['addr'])
        passengers.append(pax); next_pax += 1
        if age < 6: continue
        wants = []
        for k, (nm, price, basis, mn) in PACKAGES.items():
            if age < mn: continue
            prob = {1: 0.35 if age < 21 else 0.12, 2: 0.38, 3: 0.2, 4: 0.22 if age >= 13 else 0.03, 5: 0.25,
                    6: 0.18, 7: 0.22, 8: 0.1, 9: 0.12, 10: 0.08 if t['nights'] >= 7 else 0.02}[k]
            if random.random() < prob: wants.append(k)
        for k in wants:
            pp_rows.append((rand_day(booked_on, min(TODAY, start - dt.timedelta(days=1))), pax['id'], k))
            g['_pkgs'].append(k)
        pax['_pkgs'] = wants
    total = cost_of(g)
    g['total'] = total
    # payments
    past = t['start'].date() <= TODAY
    plan = status_hint or ('full' if past else random.choices(['full', 'deposit', 'none', 'partial'], weights=[35, 35, 15, 15])[0])
    g['plan'] = plan
    amounts = []
    if plan == 'full':
        n = random.choice([1, 1, 2, 2, 3])
        left = total
        for i in range(n - 1):
            a = money(total * random.uniform(0.15, 0.4)); amounts.append(a); left = money(left - a)
        amounts.append(left)
    elif plan == 'deposit':
        amounts.append(money(total * random.choice([0.1, 0.2, 0.25])))
    elif plan == 'partial':
        amounts.append(money(total * random.uniform(0.2, 0.35))); amounts.append(money(total * random.uniform(0.15, 0.3)))
    last_ok = min(TODAY, start - dt.timedelta(days=1))
    d = booked_on
    for a in amounts:
        if a <= 0: continue
        d = rand_day(d, last_ok)
        payments.append(dict(id=next_pay, date=d, amount=a, method=random.choice(METHODS), group=g['id'], status='PAID'))
        next_pay += 1
    groups.append(g)
    return g

def staff_time(day):
    return dt.datetime.combine(day, dt.time(random.randint(8, 18), random.randint(0, 59), random.randint(0, 59)))

def cancel(g):
    """Cancelled before sailing: rooms freed, packages removed, payments refunded (logged)."""
    t = by_id[g['trip']]
    g['status'] = 'CANCELLED'
    for rid, typ in g['_rooms']:
        trip_rooms[(t['id'], rid)][1] = None
    ids = {p['id'] for p in passengers if p['group'] == g['id']}
    pp_rows[:] = [r for r in pp_rows if r[1] not in ids]
    g['_pkgs'] = []; g['_nightly'] = 0; g['total'] = 0
    when = None
    for p in payments:
        if p['group'] == g['id'] and p['status'] == 'PAID':
            when = staff_time(rand_day(p['date'], min(TODAY, t['start'].date() - dt.timedelta(days=1))))
            pay_hist.append(dict(pid=p['id'], gid=g['id'], type='UPDATE', oa=p['amount'], na=p['amount'], om=p['method'], nm=p['method'],
                                 os='PAID', ns='REFUNDED', od=p['date'], nd=p['date'], by=random.choice(FINANCE + ['customer:' + str(g['customer'])]), at=when))
            p['status'] = 'REFUNDED'

# --- fill each trip to a target occupancy
for t in trips:
    start = t['start'].date()
    lead = (start - TODAY).days
    if start <= TODAY: occ = random.uniform(0.6, 0.97)
    elif lead <= 120: occ = random.uniform(0.45, 0.9)
    elif lead <= 365: occ = random.uniform(0.2, 0.6)
    else: occ = random.uniform(0.03, 0.3)
    occ = min(1.0, occ * (1.15 if season_factor(start) > 1.1 else 1.0))
    if t['tag'] == 'holiday': occ = 1.0
    t['target'] = occ
    rooms_total = len(ship_rooms[t['ship']])
    fails = 0
    summer = start.month in (6, 7, 8) or season_factor(start) > 1.3
    while fails < 25:
        booked = sum(1 for rid, _ in ship_rooms[t['ship']] if trip_rooms[(t['id'], rid)][1] is not None)
        if booked >= rooms_total * occ: break
        kind = random.choices(['Family', 'Friends', 'Individual', 'Reunion'],
                              weights=[45 if summer else 30, 35, 22, 3 if summer else 1])[0]
        cust, h = None, None
        if customers and random.random() < 0.22:          # returning customer
            cust = random.choice(customers); h = cust['hh']; kind = 'Individual' if len(h['people']) == 1 else ('Friends' if h['people'][0]['last'] != h['people'][-1]['last'] else 'Family')
            if len(h['people']) >= 9: kind = 'Reunion'
        if book(t, kind, cust, h) is None: fails += 1

# --- showcase: one empty future trip, one VIP customer, cancellations, edits
empty_trip = next(t for t in trips if t['start'].date() > D(2027, 6, 1) and t['ship'] == 12)
for g in [g for g in groups if g['trip'] == empty_trip['id']]:
    pass
# rebuild: drop bookings on the chosen empty trip
drop = {g['id'] for g in groups if g['trip'] == empty_trip['id']}
if drop:
    groups[:] = [g for g in groups if g['id'] not in drop]
    dpax = {p['id'] for p in passengers if p['group'] in drop}
    passengers[:] = [p for p in passengers if p['group'] not in drop]
    pp_rows[:] = [r for r in pp_rows if r[1] not in dpax]
    payments[:] = [p for p in payments if p['group'] not in drop]
    for k, v in trip_rooms.items():
        if v[1] in drop: v[1] = None
    keep_c = {g['customer'] for g in groups}
    customers[:] = [c for c in customers if c['id'] in keep_c or c['id'] in {x['customer'] for x in groups}]
# renumber everything densely after the drop
def renumber():
    gmap = {g['id']: i for i, g in enumerate(groups, 26)}
    for g in groups: g['id'] = gmap[g['id']]
    for v in trip_rooms.values():
        if v[1] is not None: v[1] = gmap[v[1]]
    pmap = {}
    for i, p in enumerate(passengers, 65):
        pmap[p['id']] = i; p['id'] = i; p['group'] = gmap[p['group']]
    pp_rows[:] = [(d, pmap[pid], k) for d, pid, k in pp_rows]
    for i, p in enumerate(payments, 46):
        p['id'] = i; p['group'] = gmap[p['group']]
    cmap = {c['id']: i for i, c in enumerate(customers, 26)}
    for c in customers: c['id'] = cmap[c['id']]
    for g in groups: g['customer'] = cmap[g['customer']]
renumber()
by_group = {g['id']: g for g in groups}

# cancellations: ~4% of future bookings that have payments
future_paid = [g for g in groups if by_id[g['trip']]['start'].date() > TODAY and by_id[g['trip']]['tag'] != 'holiday'
               and any(p['group'] == g['id'] for p in payments)]   # keep the holiday cruise fully sold out
for g in random.sample(future_paid, max(3, len(future_paid) // 25)):
    cancel(g)

# duplicate charge refunded by finance (~1.5% of payments)
for p in random.sample([p for p in payments if p['status'] == 'PAID' and by_group[p['group']]['status'] == 'ACTIVE'], len(payments) // 70):
    dup = dict(id=None, date=p['date'], amount=p['amount'], method=p['method'], group=p['group'], status='REFUNDED')
    payments.append(dup)
    dup['_hist'] = True
for i, p in enumerate(sorted([p for p in payments if p['id'] is None], key=lambda x: x['date'])):
    p['id'] = max(x['id'] or 0 for x in payments) + 1
    pay_hist.append(dict(pid=p['id'], gid=p['group'], type='UPDATE', oa=p['amount'], na=p['amount'], om=p['method'], nm=p['method'],
                         os='PAID', ns='REFUNDED', od=p['date'], nd=p['date'], by=random.choice(FINANCE),
                         at=staff_time(min(TODAY, p['date'] + dt.timedelta(days=random.randint(1, 4))))))
# corrections: wrong method / wrong amount fixed by staff (~2%)
for p in random.sample([p for p in payments if p['status'] == 'PAID'], len(payments) // 50):
    at = staff_time(min(TODAY, p['date'] + dt.timedelta(days=random.randint(0, 3))))
    if random.random() < 0.6:
        old = random.choice([m for m in set(METHODS) if m != p['method']])
        pay_hist.append(dict(pid=p['id'], gid=p['group'], type='UPDATE', oa=p['amount'], na=p['amount'], om=old, nm=p['method'],
                             os='PAID', ns='PAID', od=p['date'], nd=p['date'], by=random.choice(FINANCE), at=at))
    else:
        old = money(p['amount'] * random.choice([10, 0.1, 1.1]))   # typo'd amount
        if old <= 0: continue
        pay_hist.append(dict(pid=p['id'], gid=p['group'], type='UPDATE', oa=old, na=p['amount'], om=p['method'], nm=p['method'],
                             os='PAID', ns='PAID', od=p['date'], nd=p['date'], by=random.choice(FINANCE), at=at))
# deleted test payments (row gone, history remains)
for i in range(6):
    g = random.choice(groups)
    pay_hist.append(dict(pid=90000 + i, gid=g['id'], type='DELETE', oa=1.00, na=None, om='Credit Card', nm=None,
                         os='PAID', ns=None, od=TODAY - dt.timedelta(days=30 * i + 3), nd=None, by='admin',
                         at=staff_time(TODAY - dt.timedelta(days=30 * i + 2))))

# price history: chains that end at today's price
for (tid, rid), v in trip_rooms.items():
    t = by_id[tid]
    if random.random() > 0.07: continue
    lo = t['start'].date() - dt.timedelta(days=240)
    hi = min(TODAY, t['start'].date() - dt.timedelta(days=2))
    if hi <= lo: continue
    n = random.choice([1, 1, 1, 2, 3])
    prices = [v[0]]
    for _ in range(n):
        prices.insert(0, money(prices[0] / random.choice([1.08, 1.12, 1.2, 0.9, 0.85, 0.95])))
    days = sorted(rand_day(lo, hi) for _ in range(n))
    for i in range(n):
        price_hist.append(dict(trip=tid, room=rid, old=prices[i], new=prices[i + 1], by=random.choice(PRICERS), at=staff_time(days[i])))

# ---------------------------------------------------------------- showcase picks for the guide
def pax_of(gid): return [p for p in passengers if p['group'] == gid]
def trip_occ(t):
    tot = len(ship_rooms[t['ship']]); b = sum(1 for rid, _ in ship_rooms[t['ship']] if trip_rooms[(t['id'], rid)][1])
    return b, tot
cust_groups = defaultdict(list)
for g in groups: cust_groups[g['customer']].append(g)
vip = max(customers, key=lambda c: len(cust_groups[c['id']]))
ages = [(age_on(p['birth'], by_id[by_group[p['group']]['trip']]['start'].date()), p) for p in passengers]
oldest = max(ages, key=lambda x: x[0]); youngest = min(ages, key=lambda x: (x[0], -x[1]['birth'].toordinal()))
reunions = [g for g in groups if g.get('kind') == 'Reunion' and g['status'] == 'ACTIVE']
sold_out = [t for t in trips if trip_occ(t)[0] == trip_occ(t)[1]]
def paid(gid): return money(sum(p['amount'] for p in payments if p['group'] == gid and p['status'] == 'PAID'))
unpaid = sorted([g for g in groups if g['status'] == 'ACTIVE' and paid(g['id']) == 0 and by_id[g['trip']]['start'].date() > TODAY], key=lambda g: -g['total'])
teen_blocked = [(a, p) for a, p in ages if 18 <= a < 21 and by_id[by_group[p['group']]['trip']]['start'].date() > TODAY and by_group[p['group']]['status'] == 'ACTIVE']
under6 = [(a, p) for a, p in ages if a < 6 and by_id[by_group[p['group']]['trip']]['start'].date() > TODAY and by_group[p['group']]['status'] == 'ACTIVE']
never = []
for i in range(12):   # signed up, never booked
    nat = random.choices(list(NAT_WEIGHTS), weights=list(NAT_WEIGHTS.values()))[0]
    h = household(nat, TODAY, 'Individual'); c = new_customer(h['people'][0], h)
    c['id'] = 26 + len(customers) - 1; never.append(c)

def tinfo(t):
    b, tot = trip_occ(t)
    return dict(trip_id=t['id'], name=t['name'], ship=t['ship'], start=ds(t['start']), end=ds(t['end']), rooms_booked=b, rooms=tot)
def ginfo(g):
    c = next(c for c in customers if c['id'] == g['customer'])
    return dict(group_id=g['id'], login=c['email'].split('@')[0], trip_id=g['trip'], type=g['type'], passengers=len(pax_of(g['id'])),
                total=g['total'], paid=paid(g['id']), status=g['status'])
showcase = {
    'sailing_today': tinfo(next(t for t in trips if t['start'].date() <= TODAY < t['end'].date())),
    'sailing_demo_week': tinfo(next(t for t in trips if t['ship'] == 13 and t['start'].date() == D(2026, 12, 12))),
    'holiday_sold_out': tinfo(next(t for t in trips if t['tag'] == 'holiday')),
    'other_sold_out': [tinfo(t) for t in sold_out if t['tag'] != 'holiday'][:3],
    'empty_future_trip': tinfo(empty_trip),
    'longest_trip': tinfo(max(trips, key=lambda t: (t['nights'], -t['id']))),
    'shortest_trip': tinfo(min(trips, key=lambda t: (t['nights'], t['id']))),
    'one_way_trip': tinfo(next(t for t in trips if t['start_port'] != t['end_port'])),
    'med_trip': tinfo(next(t for t in trips if t['region'] == 'Med' and t['start'].date() > TODAY)),
    'vip_customer': dict(login=vip['email'].split('@')[0], customer_id=vip['id'], bookings=len(cust_groups[vip['id']]),
                         groups=[g['id'] for g in cust_groups[vip['id']]]),
    'family_reunion': ginfo(reunions[0]) if reunions else None,
    'biggest_unpaid': ginfo(unpaid[0]) if unpaid else None,
    'cancelled': [ginfo(g) for g in groups if g['status'] == 'CANCELLED'][:3],
    'oldest_passenger': dict(passenger_id=oldest[1]['id'], name=oldest[1]['first'] + ' ' + oldest[1]['last'], age=oldest[0], group_id=oldest[1]['group']),
    'youngest_passenger': dict(passenger_id=youngest[1]['id'], name=youngest[1]['first'] + ' ' + youngest[1]['last'], age=youngest[0], group_id=youngest[1]['group']),
    'age_18_20_no_bar': [dict(passenger_id=p['id'], age=a, group_id=p['group']) for a, p in teen_blocked[:2]],
    'under_6_no_packages': [dict(passenger_id=p['id'], age=a, group_id=p['group']) for a, p in under6[:2]],
    'never_booked_logins': [c['email'].split('@')[0] for c in never[:3]],
}

# ---------------------------------------------------------------- CHECKS
errs = []
seen_rooms = set()
for (tid, rid), (price, gid) in trip_rooms.items():
    if price <= 0: errs.append(('price', tid, rid))
    if gid is not None and by_group[gid]['trip'] != tid: errs.append(('room on wrong trip', tid, rid))
for g in groups:
    t = by_id[g['trip']]; start = t['start'].date()
    gp = pax_of(g['id'])
    if g['status'] == 'ACTIVE':
        beds = sum(TYPES[next(typ for r, typ in ship_rooms[t['ship']] if r == rid)][1] for (tid, rid), (_, gid) in trip_rooms.items() if gid == g['id'])
        need = sum(1 for p in gp if age_on(p['birth'], start) >= 5)
        if beds < need: errs.append(('beds', g['id']))
        if g['type'] == 'Individual' and len(gp) != 1: errs.append(('individual', g['id']))
    if paid(g['id']) > g['total'] + 0.001: errs.append(('overpaid', g['id'], paid(g['id']), g['total']))
pk = set()
pmap = {p['id']: p for p in passengers}
for d, pid, k in pp_rows:
    p = pmap[pid]; g = by_group[p['group']]; start = by_id[g['trip']]['start'].date()
    a = age_on(p['birth'], start)
    if a < 6 or a < PACKAGES[k][3]: errs.append(('age', pid, k, a))
    if (pid, k) in pk: errs.append(('dup pkg', pid, k))
    pk.add((pid, k))
    if d > TODAY or d >= start + dt.timedelta(days=1): errs.append(('pkg date', pid))
for s in range(1, 17):
    ts = sorted([(t['start'], t['end']) for t in trips if t['ship'] == s] + PART1_TRIPS.get(s, []))
    for (a, b), (c, d) in zip(ts, ts[1:]):
        if c < b: errs.append(('ship overlap', s, a, c))
for t in trips:
    if not t['end'] > t['start']: errs.append(('trip dates', t['id']))
for seq, arr, dep, tid, port in stops:
    t = by_id[tid]
    if not (t['start'] < arr < dep < t['end']): errs.append(('stop time', tid, port))
if len({(s[3], s[4]) for s in stops}) != len(stops): errs.append('dup stop')
for p in payments:
    if p['amount'] <= 0 or p['date'] > TODAY: errs.append(('payment', p['id']))
emails = [c['email'] for c in customers]
if len(set(emails)) != len(emails): errs.append('dup customer email')
users = [e.split('@')[0] for e in emails]
if len(set(users)) != len(users) or any(len(u) > 30 for u in users): errs.append('bad usernames')
if any(u in ('priya.shah', 'wei.zhang', 'emma.wilson') for u in users): errs.append('clash with story logins')
for h in price_hist:
    if h['old'] <= 0 or h['at'].date() > TODAY: errs.append(('price hist', h))
rooms_nos = defaultdict(set)
for sid, rno, deck, ship, typ, loc in staterooms:
    if rno in rooms_nos[ship]: errs.append(('room no', ship, rno))
    rooms_nos[ship].add(rno)
    if deck > SHIP_DECKS[ship] or deck < 1: errs.append(('deck', sid))
if errs: print(errs[:10]); import collections; u=[e.split("@")[0] for e in emails]; print([x for x,c in collections.Counter(u).items() if c>1][:10], [x for x in u if len(x)>30][:5]); raise SystemExit(1)

# ---------------------------------------------------------------- write SQL
def q(v):
    if v is None: return 'NULL'
    if isinstance(v, (int, float)): return f'{v:.2f}' if isinstance(v, float) else str(v)
    if isinstance(v, dt.datetime): return f"'{dts(v)}'"
    if isinstance(v, dt.date): return f"'{ds(v)}'"
    return "'" + str(v).replace("'", "''") + "'"

lines = []
def insert(table, cols, rows, chunk=400):
    lines.append(f'-- {table}: {len(rows)} rows')
    for i in range(0, len(rows), chunk):
        part = rows[i:i + chunk]
        lines.append(f'INSERT INTO {table} ({", ".join(cols)}) VALUES')
        lines.append(',\n'.join('  (' + ', '.join(q(v) for v in r) + ')' for r in part) + ';')
    lines.append('')

HASH = '$2b$12$RidqjVltSRTmkAA6FiumG.5xg4HWOwSSbjugz9WXT4ppiL3PKRgSe'
insert('APT_PORT', ['PORT_ID', 'PORT_NAME', 'STREET_ADDRESS', 'CITY', 'STATE_PROVINCE', 'COUNTRY', 'POSTAL_CODE', 'NEAREST_AIRPORT', 'PARKING_SPOTS'], NEW_PORTS)
insert('APT_SHIP', ['SHIP_ID', 'SHIP_NAME', 'TOTAL_DECKS'], NEW_SHIPS)
insert('APT_STATEROOM', ['STATEROOM_ID', 'ROOM_NO', 'DECK_NO', 'SHIP_ID', 'TYPE_ID', 'ROOM_LOCATION'], staterooms)
insert('APT_TRIP', ['TRIP_ID', 'TRIP_NAME', 'START_DATETIME', 'END_DATETIME', 'START_PORT_ID', 'END_PORT_ID', 'SHIP_ID'],
       [(t['id'], t['name'], t['start'], t['end'], t['start_port'], t['end_port'], t['ship']) for t in sorted(trips, key=lambda t: t['id'])])
insert('APT_PORT_STOP', ['STOP_SEQ', 'ARRIVAL_DATETIME', 'DEPARTURE_DATETIME', 'TRIP_ID', 'PORT_ID'], stops)
insert('APT_EMPLOYEE', ['EMPLOYEE_ID', 'FIRST_NAME', 'LAST_NAME', 'EMAIL', 'PHONE', 'JOB_TITLE', 'HIRE_DATE'],
       [(6 + i, f, l, f'{f}.{l}@carecruise.com'.lower(), f'+1 305-555-{120 + i:04d}', tt, hd) for i, (f, l, tt, hd, u) in enumerate(NEW_EMPLOYEES)])
insert('APT_USER', ['USERNAME', 'PASSWORD_HASH', 'USER_ROLE', 'EMPLOYEE_ID'], [(u, HASH, 'employee', 6 + i) for i, (f, l, tt, hd, u) in enumerate(NEW_EMPLOYEES)])
insert('APT_CUSTOMER', ['CUSTOMER_ID', 'FIRST_NAME', 'LAST_NAME', 'EMAIL', 'PHONE'], [(c['id'], c['first'], c['last'], c['email'], c['phone']) for c in customers])
insert('APT_USER', ['USERNAME', 'PASSWORD_HASH', 'USER_ROLE', 'CUSTOMER_ID'], [(c['email'].split('@')[0], HASH, 'customer', c['id']) for c in customers])
insert('APT_PASSENGER_GROUP', ['GROUP_ID', 'GROUP_TYPE', 'TRIP_ID', 'CUSTOMER_ID', 'BOOKING_STATUS'], [(g['id'], g['type'], g['trip'], g['customer'], g['status']) for g in groups])
insert('APT_PASSENGER', ['PASSENGER_ID', 'FIRST_NAME', 'LAST_NAME', 'BIRTH_DATE', 'GENDER', 'NATIONALITY', 'EMAIL', 'PHONE', 'STREET_ADDRESS', 'CITY', 'STATE_PROVINCE', 'COUNTRY', 'POSTAL_CODE', 'GROUP_ID'],
       [(p['id'], p['first'], p['last'], p['birth'], p['gender'], p['nat'], p['email'], p['phone'], p['street'], p['city'], p['state'], p['country'], p['postal'], p['group']) for p in passengers])
insert('APT_TRIP_STATEROOM', ['PRICE_PER_NIGHT', 'GROUP_ID', 'TRIP_ID', 'STATEROOM_ID'], [(v[0], v[1], tid, rid) for (tid, rid), v in sorted(trip_rooms.items())])
insert('APT_PASSENGER_PACKAGE', ['PURCHASE_DATE', 'PASSENGER_ID', 'PACKAGE_ID'], sorted(pp_rows, key=lambda r: (r[1], r[2])))
insert('APT_PAYMENT', ['PAYMENT_ID', 'PAYMENT_DATE', 'AMOUNT_USD', 'PAYMENT_METHOD', 'GROUP_ID', 'PAYMENT_STATUS'],
       [(p['id'], p['date'], p['amount'], p['method'], p['group'], p['status']) for p in sorted(payments, key=lambda p: p['id'])])
insert('APT_TRIP_STATEROOM_HIST', ['TRIP_ID', 'STATEROOM_ID', 'OLD_PRICE', 'NEW_PRICE', 'CHANGED_BY', 'CHANGED_AT'],
       [(h['trip'], h['room'], h['old'], h['new'], h['by'], h['at']) for h in sorted(price_hist, key=lambda h: h['at'])])
insert('APT_PAYMENT_HIST', ['PAYMENT_ID', 'GROUP_ID', 'CHANGE_TYPE', 'OLD_AMOUNT', 'NEW_AMOUNT', 'OLD_METHOD', 'NEW_METHOD', 'OLD_STATUS', 'NEW_STATUS', 'OLD_PAY_DATE', 'NEW_PAY_DATE', 'CHANGED_BY', 'CHANGED_AT'],
       [(h['pid'], h['gid'], h['type'], h['oa'], h['na'], h['om'], h['nm'], h['os'], h['ns'], h['od'], h['nd'],
         h['by'] if not str(h['by']).startswith('customer:') else next(c['email'].split('@')[0] for c in customers if c['id'] == int(h['by'][9:])), h['at'])
        for h in sorted(pay_hist, key=lambda h: h['at'])])

counts = dict(ports=len(NEW_PORTS), ships=len(NEW_SHIPS), staterooms=len(staterooms), trips=len(trips), stops=len(stops),
              employees=len(NEW_EMPLOYEES), customers=len(customers), groups=len(groups), passengers=len(passengers),
              trip_rooms=len(trip_rooms), packages_sold=len(pp_rows), payments=len(payments),
              price_changes=len(price_hist), payment_changes=len(pay_hist))
header = f"""-- =====================================================================
-- CS-GY 6083 Project - CARE Cruise Line (Team APT)
-- 08_bulk_data.sql : large, varied demo data (Aditya)
-- GENERATED by tools/generate_bulk_data.py - do not edit by hand; change the
-- script and re-run it. Run AFTER 06_views.sql and BEFORE 09_demo_stories.sql.
--
-- Data is "as of" {ds(TODAY)}: trips from Jan 2026 (finished) to Dec 2028.
-- Rows added: {json.dumps(counts)}
-- Every customer and staff login uses the password Care@2026.
-- History rows are inserted with their original dates (triggers only fire
-- on UPDATE/DELETE, so they don't run here).
-- =====================================================================

USE atp_care;
SET autocommit = 0;

"""
open(OUT, 'w').write(header + '\n'.join(lines) + '\nCOMMIT;\nSET autocommit = 1;\n\nSELECT COUNT(*) AS TRIPS FROM APT_TRIP;\n')
json.dump(dict(counts=counts, showcase=showcase), open(GUIDE, 'w'), indent=2, default=str)
print(json.dumps(counts, indent=1))
print('file MB', round(os.path.getsize(OUT) / 1e6, 2))
