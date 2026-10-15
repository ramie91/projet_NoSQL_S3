"""Index marque/modèle inféré des noms, avec catégorie inconnue explicite."""

import re
import unicodedata
from pathlib import PurePosixPath

UNKNOWN_MAKE = "Marque non identifiée"
UNKNOWN_MODEL = "Modèle non identifié"
VERSION = 2
ALIASES = {
    "Alfa Romeo": ["alfa", "alfa romeo"],
    "Audi": ["audi"],
    "BMW": ["bmw"],
    "Volkswagen": ["vw", "volkswagen"],
    "Mercedes-Benz": ["mercedes", "mercedes benz"],
    "Chevrolet": ["chevrolet", "chevrole"],
    "Hyundai": ["hyundai", "hiunday"],
    "Citroën": ["citroen"],
    "Škoda": ["skoda"],
    "SEAT": ["seat"],
    "Fiat": ["fiat"],
    "Ford": ["ford"],
    "Opel": ["opel"],
    "Peugeot": ["peugeot"],
    "Renault": ["renault"],
    "Dacia": ["dacia"],
    "Suzuki": ["suzuki"],
    "Volvo": ["volvo"],
    "Honda": ["honda"],
    "Toyota": ["toyota"],
    "Kia": ["kia"],
    "Nissan": ["nissan"],
    "Mazda": ["mazda"],
    "Mitsubishi": ["mitsubishi"],
    "Saab": ["saab"],
    "Lancia": ["lancia"],
    "Chrysler": ["chrysler"],
    "Jeep": ["jeep"],
    "Dodge": ["dodge"],
    "Jaguar": ["jaguar"],
    "Land Rover": ["land rover", "landrover"],
    "MINI": ["mini"],
    "Porsche": ["porsche"],
    "Ferrari": ["ferrari"],
    "Smart": ["smart"],
    "Iveco": ["iveco"],
    "MAN": ["man"],
    "Scania": ["scania"],
    "Ducati": ["ducati"],
    "Cagiva": ["cagiva"],
    "Lada": ["lada"],
    "Daewoo": ["daewoo"],
    "Daihatsu": ["daihatsu"],
    "Corvette": ["corvette"],
    "Hummer": ["hummer"],
    "Subaru": ["subaru"],
    "Isuzu": ["isuzu"],
    "Rover": ["rover"],
    "Agrale": ["agrale"],
    "Alpina": ["alpina"],
    "Bentley": ["bentley"],
    "Lamborghini": ["lamborghini"],
    "Maserati": ["maserati"],
    "McLaren": ["mclaren"],
    "Sennebogen": ["sennebogen"],
    "Vermeer": ["vermeer"],
    "Wuling": ["wuling"],
    "Sea-Doo": ["sea doo", "sea-doo"],
    "DAF": ["daf"],
    "Irisbus": ["irisbus"],
}
MODELS = {
    "Audi": "RS6 RS4 RS3 S8 S6 S4 S3 A8 A7 A6 A5 A4 A3 A2 A1 Q7 Q5 Q3 TT 80 100".split(),
    "BMW": "S1000RR M5 M3 X6 X5 X3 X1 760 750 740 730 635 630 535 530 525 520 335 330 328 325 323 320 318 316 135 130 123 120 118 116 E60 E46 E36 E39 E90 E91 E92".split(),
    "Volkswagen": "Transporter Touareg Touran Scirocco Sharan Passat Phaeton Golf Jetta Polo Bora Beetle Caddy Crafter Lupo Fox T4 T5".split(),
    "Alfa Romeo": "Giulietta Giulia Brera Spider Mito GT 166 164 159 156 155 147 146 145 75".split(),
    "Mercedes-Benz": [
        "Classe A",
        "Classe B",
        "Classe C",
        "Classe E",
        "Classe S",
        "Vito",
        "Viano",
        "Sprinter",
        "CLK",
        "SLK",
        "ML",
        "GL",
        "CLS",
    ],
    "Fiat": [
        "Grande Punto",
        "Punto",
        "Panda",
        "Bravo",
        "Brava",
        "Stilo",
        "Doblo",
        "Ducato",
        "Ulysse",
        "Coupe",
        "Croma",
        "Multipla",
        "Marea",
        "Seicento",
        "Cinquecento",
        "Uno",
        "Tipo",
    ],
    "Ford": [
        "Focus C-MAX",
        "Focus",
        "Fiesta",
        "Mondeo",
        "Galaxy",
        "Transit",
        "Kuga",
        "Ka",
        "Escort",
        "Fusion",
    ],
    "Opel": "Astra Corsa Vectra Zafira Omega Combo Meriva Insignia Agila Signum Vivaro".split(),
    "Peugeot": "508 5008 407 406 405 4007 308 307 306 3008 207 206 205 2008 107 106 807 806 607 605 Partner Boxer Expert".split(),
    "Renault": [
        "Scénic",
        "Scenic",
        "Senic",
        "Megane",
        "Clio",
        "Laguna",
        "Trafic",
        "Master",
        "Kangoo",
        "Espace",
        "Twingo",
        "Vel Satis",
        "19",
        "21",
    ],
    "SEAT": "Leon Ibiza Toledo Altea Cordoba Arosa Exeo".split(),
    "Škoda": "Octavia Fabia Superb Roomster Yeti".split(),
    "Dacia": "Logan Sandero Duster".split(),
    "Citroën": "Xsara Picasso Xantia Berlingo Jumper Jumpy Saxo C1 C2 C3 C4 C5 C6 C8 AX ZX".split(),
    "Volvo": "XC90 XC70 XC60 S80 S70 S60 S40 V70 V60 V50 V40 C70 C30 850 940 960".split(),
    "Hyundai": [
        "Tucson",
        "Santa Fe",
        "Getz",
        "Accent",
        "Coupe",
        "Matrix",
        "Sonata",
        "Elantra",
        "i10",
        "i20",
        "i30",
    ],
    "Kia": "Sorento Sportage Carens Carnival Picanto Rio Ceed".split(),
    "Suzuki": ["Wagon R", "Swift", "Vitara", "Jimny", "Ignis"],
    "Honda": "Civic Accord CRV Jazz S2000".split(),
    "Toyota": ["Corolla", "Yaris", "Avensis", "Hilux", "Land Cruiser", "RAV4"],
    "Nissan": "Micra Almera Primera Navara Qashqai Patrol XTrail".split(),
    "Porsche": "911 996 997 Boxster Cayenne Cayman Panamera".split(),
    "Saab": ["9-3", "9-5", "900", "9000"],
    "Lancia": "Delta Lybra Ypsilon Thesis Kappa Phedra".split(),
    "Land Rover": ["Discovery", "Defender", "Freelander", "Range Rover"],
    "Mazda": ["2", "3", "5", "6", "323", "626", "RX8", "MX5"],
    "Iveco": ["Daily", "Stralis"],
    "Smart": ["Fortwo", "Forfour", "Roadster"],
}


def normalize(text):
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c)
    )


def infer_vehicle(record):
    path = record.get("source_path") or record.get("filename", "")
    parts = [normalize(p) for p in PurePosixPath(path.replace("\\", "/")).parts]
    group = normalize(record.get("source_group", ""))
    make = UNKNOWN_MAKE
    for candidate, aliases in ALIASES.items():
        if group in aliases or any(part in aliases for part in parts[:-1]):
            make = candidate
            break
    if make == UNKNOWN_MAKE:
        text = "/".join(parts)
        for candidate, aliases in ALIASES.items():
            if any(
                re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?=$|[\W_]|[0-9])", text)
                for alias in aliases
            ):
                make = candidate
                break
    model = UNKNOWN_MODEL
    if make != UNKNOWN_MAKE:
        # Les dossiers sont prioritaires : un fichier nommé Pand... dans Fiat/PUNTO reste Punto.
        for part in parts:
            text = part.replace("_", " ")
            for alias in ALIASES[make]:
                text = re.sub(re.escape(alias) + r"(?=[0-9])", alias + " ", text)
            for candidate in sorted(MODELS.get(make, []), key=len, reverse=True):
                token = normalize(candidate)
                if re.search(
                    r"(?<![a-z0-9])" + re.escape(token) + r"(?=$|[\W_]|[0-9]|[dDiI])", text
                ):
                    model = "Scénic" if candidate in ("Scenic", "Senic") else candidate
                    break
            if model != UNKNOWN_MODEL:
                break
    return {
        "vehicle_make": make,
        "vehicle_model": model,
        "vehicle_basis": "filename/path inference",
        "vehicle_index_version": VERSION,
    }
