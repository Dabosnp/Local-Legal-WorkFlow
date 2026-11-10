"""Invented vocabulary for the synthetic corpus. No real client data (INV-7)."""

MALE_NAMES = (
    "Marco", "Luca", "Giovanni", "Paolo", "Andrea", "Matteo", "Stefano", "Davide", "Roberto",
    "Franco", "Giorgio", "Alberto", "Fabio", "Daniele", "Simone", "Riccardo", "Emilio", "Sergio",
)  # fmt: skip
FEMALE_NAMES = (
    "Maria", "Anna", "Giulia", "Laura", "Chiara", "Elena", "Sara", "Francesca", "Paola",
    "Silvia", "Martina", "Elisa", "Roberta", "Claudia", "Federica", "Valentina", "Alessia",
)  # fmt: skip
SURNAMES = (
    "Bianchi", "Verdi", "Neri", "Galli", "Conti", "Greco", "Fontana", "Moretti", "Barbieri",
    "Lombardi", "Giordano", "Rinaldi", "Caruso", "Ferri", "Leone", "Martini", "Vitale", "Serra",
    "Coppola", "De Angelis", "Pellegrini", "Marini", "Sala", "Gentile", "Fabbri", "Monti",
)  # fmt: skip

# Public cadastral codes of a few large cities: (city, code, postal code, province).
CITIES = (
    ("Roma", "H501", "00100", "RM"),
    ("Milano", "F205", "20100", "MI"),
    ("Napoli", "F839", "80100", "NA"),
    ("Torino", "L219", "10100", "TO"),
    ("Bologna", "A944", "40100", "BO"),
    ("Firenze", "D612", "50100", "FI"),
    ("Genova", "D969", "16100", "GE"),
    ("Palermo", "G273", "90100", "PA"),
    ("Bari", "A662", "70100", "BA"),
    ("Venezia", "L736", "30100", "VE"),
    ("Verona", "L781", "37100", "VR"),
    ("Padova", "G224", "35100", "PD"),
    ("Trieste", "L424", "34100", "TS"),
    ("Brescia", "B157", "25100", "BS"),
    ("Perugia", "G478", "06100", "PG"),
)

STREETS = (
    "Via Roma", "Via Garibaldi", "Corso Italia", "Via Mazzini", "Piazza Dante", "Via Verdi",
    "Viale Europa", "Via dei Mille", "Via Cavour", "Via Manzoni", "Largo Colombo", "Via Volta",
)  # fmt: skip

COMPANY_PREFIXES = (
    "Alfa", "Beta", "Gamma", "Delta", "Omega", "Sigma", "Nova", "Orizzonte", "Vega", "Aurora",
    "Tirreno", "Adriatica", "Ponente", "Levante", "Mediterranea",
)  # fmt: skip
COMPANY_SECTORS = (
    "Costruzioni", "Servizi", "Trasporti", "Immobiliare", "Consulting", "Logistica", "Forniture",
    "Impianti",
)  # fmt: skip
COMPANY_FORMS = ("S.r.l.", "S.p.A.", "S.n.c.", "S.a.s.")

# Fictitious ABI codes (not assigned to any real bank) and generic bank names.
FICTITIOUS_ABI = ("99001", "99002", "99003", "99004", "99005")
BANK_NAMES = ("Banca Esempio", "Istituto di Credito Generico", "Cassa di Risparmio Fittizia")

# Reserved domains only (RFC 2606 / RFC 6761).
EMAIL_DOMAINS = (
    "example.com",
    "example.org",
    "example.net",
    "studio.example",
    "mail.test",
    "studio-legale.example",
)
PEC_DOMAINS = ("pec.example.com", "pec.example.org", "legale.example")

MOBILE_PREFIXES = ("320", "328", "333", "338", "340", "347", "349", "366", "380", "392")
LANDLINE_PREFIXES = ("06", "02", "081", "011", "051", "055", "010", "091", "080", "041", "045")

MONTHS = (
    "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto",
    "settembre", "ottobre", "novembre", "dicembre",
)  # fmt: skip

# Plate letters exclude I, O, Q, U.
PLATE_LETTERS = "ABCDEFGHJKLMNPRSTVWXYZ"
