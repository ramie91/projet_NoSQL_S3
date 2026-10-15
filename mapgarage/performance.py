"""Courbes théoriques explicites : aucune puissance mesurée extraite d'un firmware."""

import math

PS_KW = 0.73549875
OEM_SOURCE = (
    "https://www.volkswagen-newsroom.com/de/der-neue-golf-gti-internationale-pressevorstellung-2976"
)
REFERENCES = [
    {
        "id": "golf7-gti-220",
        "name": "Volkswagen Golf VII GTI 220 PS (2013)",
        "make": "Volkswagen",
        "model": "Golf",
        "power_kw": 162,
        "torque_nm": 350,
        "torque_start_rpm": 1500,
        "torque_end_rpm": 4400,
        "power_rpm": 4500,
        "power_end_rpm": 6200,
        "rpm_min": 1000,
        "rpm_max": 6500,
        "source_url": OEM_SOURCE,
    },
    {
        "id": "golf7-gti-230",
        "name": "Volkswagen Golf VII GTI Performance 230 PS (2013)",
        "make": "Volkswagen",
        "model": "Golf",
        "power_kw": 169,
        "torque_nm": 350,
        "torque_start_rpm": 1500,
        "torque_end_rpm": 4600,
        "power_rpm": 4700,
        "power_end_rpm": 6200,
        "rpm_min": 1000,
        "rpm_max": 6500,
        "source_url": OEM_SOURCE,
    },
]


def curve(parameters, *, basis="user_parameters", assumptions=None, source=None):
    fields = [
        "power_kw",
        "torque_nm",
        "torque_start_rpm",
        "torque_end_rpm",
        "power_rpm",
        "power_end_rpm",
        "rpm_min",
        "rpm_max",
    ]
    clean = {}
    for key in fields:
        value = parameters.get(key)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError("Paramètre numérique fini requis : " + key)
        clean[key] = float(value)
    p, t = clean["power_kw"], clean["torque_nm"]
    low, start, end, peak, pend, high = (
        clean[k]
        for k in [
            "rpm_min",
            "torque_start_rpm",
            "torque_end_rpm",
            "power_rpm",
            "power_end_rpm",
            "rpm_max",
        ]
    )
    if not (
        1 <= p <= 1500
        and 1 <= t <= 5000
        and 400 <= low < start <= end < peak <= pend < high <= 14000
    ):
        raise ValueError("Puissance, couple ou ordre des régimes invalide.")
    peak_torque = p * 1000 / (peak * 2 * math.pi / 60)
    if peak_torque > t * 1.02 or t * end * 2 * math.pi / 60000 > p * 1.02:
        raise ValueError("Couple et régimes incompatibles avec la puissance maximale déclarée.")
    anchors = sorted(
        {low, start, end, peak, pend, high}
        | set(range(math.ceil(low / 100) * 100, math.floor(high / 100) * 100 + 1, 100))
    )
    points = []
    for rpm in anchors:
        if rpm < start:
            torque = t * (0.5 + 0.5 * (rpm - low) / (start - low))
        elif rpm <= end:
            torque = t
        elif rpm < peak:
            torque = t + (peak_torque - t) * (rpm - end) / (peak - end)
        else:
            power = p if rpm <= pend else p * (1 - 0.15 * (rpm - pend) / (high - pend))
            torque = power * 1000 / (rpm * 2 * math.pi / 60)
        torque = min(torque, p * 1000 / (rpm * 2 * math.pi / 60))
        power = torque * rpm * 2 * math.pi / 60000
        points.append(
            {
                "rpm": rpm,
                "torque_nm": round(torque, 6),
                "power_kw": round(power, 6),
                "power_ch": round(power / PS_KW, 6),
                "power_hp": round(power / PS_KW, 6),
            }
        )
    return {
        "kind": "theoretical",
        "basis": basis,
        "measured": False,
        "firmware_derived": False,
        "confidence": "low",
        "parameters": clean,
        "points": points,
        "power_unit": "ch/PS (metric horsepower)",
        "formula": "P(kW) = T(Nm) × rpm × 2π / 60000",
        "source": source,
        "assumptions": assumptions or [],
        "notice": "Simulation de forme de courbe, pas une mesure ni une prédiction validée de cette cartographie. Les limites, pertes, conditions et modifications réelles ne sont pas modélisées.",
    }


def estimate(record):
    identity = record.get("ecu_identity", {})
    nominal = identity.get("nominal_power")
    fuel = identity.get("fuel_hint")
    if identity.get("controller_role") in {"transmission", "flash_driver"} or identity.get(
        "hybrid_hint"
    ):
        return None
    if not nominal or fuel not in ("diesel", "petrol") or identity.get("status") == "conflict":
        return None
    diesel = fuel == "diesel"
    peak = 4000 if diesel else 6000
    power = nominal["power_kw"]
    torque = power * 1000 / (peak * 2 * math.pi / 60) * (1.25 if diesel else 1.18)
    parameters = {
        "power_kw": power,
        "torque_nm": torque,
        "torque_start_rpm": 1800 if diesel else 2500,
        "torque_end_rpm": 2800 if diesel else 4000,
        "power_rpm": peak,
        "power_end_rpm": peak,
        "rpm_min": 800 if diesel else 1000,
        "rpm_max": 5000 if diesel else 7000,
    }
    return curve(
        parameters,
        basis="filename_power_generic_engine_model",
        source=nominal,
        assumptions=[
            "Puissance reprise du nom, non vérifiée sur ce fichier.",
            "Carburant supposé à partir de la famille ECU : " + fuel,
            "Régimes, forme et couple maximal supposés à partir d’un modèle générique.",
            "Aucun gain de reprogrammation déduit, même si le nom indique stage/tuning.",
        ],
    )


def reference_curve(reference_id):
    reference = next((item for item in REFERENCES if item["id"] == reference_id), None)
    if reference is None:
        raise ValueError("Référence moteur inconnue.")
    return curve(
        reference,
        basis="manufacturer_nominal_specs_interpolation",
        source={"title": reference["name"], "url": reference["source_url"]},
        assumptions=[
            "Valeurs nominales constructeur pour cette version de véhicule, sans correspondance SW/HW établie avec le fichier.",
            "Interpolation entre plateaux publiés ; montée avant plateau et décroissance après 6200 tr/min supposées.",
        ],
    )
