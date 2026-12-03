"""Municipalities of the Região Metropolitana de São Paulo.

Source: https://gestaourbana.prefeitura.sp.gov.br/marco-regulatorio/pdui/entidades-publicas-da-rmsp/
"""
import datetime
import re
import unicodedata


MUNICIPALITIES = (
    "São Paulo", "Caieiras", "Cajamar", "Francisco Morato", "Franco da Rocha", "Mairiporã",
    "Arujá", "Biritiba-Mirim", "Ferraz de Vasconcelos", "Guararema", "Guarulhos",
    "Itaquaquecetuba", "Mogi das Cruzes", "Poá", "Salesópolis", "Santa Isabel", "Suzano",
    "Diadema", "Mauá", "Ribeirão Pires", "Rio Grande da Serra", "Santo André",
    "São Bernardo do Campo", "São Caetano do Sul", "Cotia", "Embu das Artes", "Embu-Guaçu",
    "Itapecerica da Serra", "Juquitiba", "São Lourenço da Serra", "Taboão da Serra",
    "Vargem Grande Paulista", "Barueri", "Carapicuíba", "Itapevi", "Jandira", "Osasco",
    "Pirapora do Bom Jesus", "Santana de Parnaíba",
)


def _normalize(value):
    value = unicodedata.normalize("NFKD", value.casefold())
    return re.sub(r"[^a-z0-9]+", " ", "".join(c for c in value if not unicodedata.combining(c))).strip()


def mentions_city(text, city):
    pattern = r"(?<!\w)" + re.escape(_normalize(city)) + r"(?!\w)"
    return bool(re.search(pattern, _normalize(text)))


def cities_for_day(day):
    offset = (day - datetime.date(2024, 1, 1)).days % len(MUNICIPALITIES)
    return MUNICIPALITIES[offset:] + MUNICIPALITIES[:offset]
