import math


def validate_comment(data):
    if not isinstance(data, dict):
        raise ValueError("Le commentaire doit être un objet JSON.")
    author, body = data.get("author"), data.get("body")
    if not isinstance(author, str) or not 1 <= len(author.strip()) <= 40:
        raise ValueError("Le pseudo doit contenir entre 1 et 40 caractères.")
    if not isinstance(body, str) or not 1 <= len(body.strip()) <= 1000:
        raise ValueError("Le commentaire doit contenir entre 1 et 1 000 caractères.")
    return {"author": author.strip(), "body": body.strip()}


def validate_carto(data):
    if not isinstance(data, dict):
        raise ValueError("Une cartographie doit être un objet JSON.")
    result = {}
    for key, label, limit in [
        ("name", "Nom", 80),
        ("make", "Marque", 40),
        ("model", "Modèle", 60),
        ("engine", "Motorisation", 80),
        ("version", "Version", 40),
    ]:
        value = data.get(key)
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= limit:
            raise ValueError(f"{label} : entre 1 et {limit} caractères requis.")
        result[key] = value.strip()
    description = data.get("description", "")
    if not isinstance(description, str) or len(description) > 2000:
        raise ValueError("Description : maximum 2 000 caractères.")
    result["description"] = description.strip()
    year = data.get("year")
    if type(year) is not int or not 1950 <= year <= 2100:
        raise ValueError("Année : un entier entre 1950 et 2100 est requis.")
    result["year"] = year
    points = data.get("points")
    if not isinstance(points, list) or not 2 <= len(points) <= 500:
        raise ValueError("La courbe doit contenir entre 2 et 500 points.")
    clean = []
    for point in points:
        if not isinstance(point, dict):
            raise ValueError("Chaque point doit contenir rpm, torque_nm et power_hp.")
        values = {}
        for key, limit in [("rpm", 20000), ("torque_nm", 5000), ("power_hp", 5000)]:
            value = point.get(key)
            if (
                type(value) not in (int, float)
                or not math.isfinite(value)
                or not 0 <= value <= limit
            ):
                raise ValueError(f"{key} : un nombre fini entre 0 et {limit} est requis.")
            values[key] = value
        clean.append(values)
    clean.sort(key=lambda point: point["rpm"])
    if len({point["rpm"] for point in clean}) != len(clean):
        raise ValueError("Les régimes moteur doivent être distincts.")
    result["points"] = clean
    return result
