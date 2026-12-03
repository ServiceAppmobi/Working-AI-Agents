import datetime
import unittest

from municipalities import MUNICIPALITIES, cities_for_day, mentions_city


class MunicipalityTests(unittest.TestCase):
    def test_exact_metro_members_and_rotation(self):
        self.assertEqual(len(MUNICIPALITIES), 39)
        self.assertEqual(len(set(MUNICIPALITIES)), 39)
        self.assertIn("Salesópolis", MUNICIPALITIES)
        self.assertIn("Juquitiba", MUNICIPALITIES)
        self.assertNotIn("Jundiaí", MUNICIPALITIES)
        first = datetime.date(2026, 12, 3)
        self.assertEqual(
            {cities_for_day(first + datetime.timedelta(days=i))[0] for i in range(39)},
            set(MUNICIPALITIES),
        )

    def test_city_matching_handles_accents_and_word_boundaries(self):
        self.assertTrue(mentions_city("Prestador em Biritiba Mirim, SP", "Biritiba-Mirim"))
        self.assertTrue(mentions_city("serviços em Sao Bernardo do Campo", "São Bernardo do Campo"))
        self.assertFalse(mentions_city("Paulista", "São Paulo"))
