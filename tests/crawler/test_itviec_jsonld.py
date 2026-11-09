"""ITviec JSON-LD shapes seen on live pages (09/11/2026): location and experience."""
from bs4 import BeautifulSoup

from src.crawler.parser import extract_location, extract_raw_experience

EMPTY = BeautifulSoup("<html><body></body></html>", "html.parser")


def place(locality, region, street="1 Street"):
    return {"@type": "Place", "address": {"@type": "PostalAddress", "addressCountry": "VN",
            "addressLocality": locality, "addressRegion": region, "streetAddress": street}}


def test_location_uses_region_when_locality_not_available():
    jp = {"jobLocation": [place("Not Available", "Hồ Chí Minh")]}
    assert extract_location(EMPTY, jp) == "Hồ Chí Minh"


def test_location_keeps_district_and_city():
    jp = {"jobLocation": [place("Quận 7", "Hồ Chí Minh")]}
    assert extract_location(EMPTY, jp) == "Quận 7, Hồ Chí Minh"


def test_location_several_places_and_dict_form():
    jp = {"jobLocation": [place("Quận 1", "Hồ Chí Minh"), place("Not Available", "Hà Nội")]}
    assert extract_location(EMPTY, jp) == "Quận 1, Hồ Chí Minh, Hà Nội"
    assert extract_location(EMPTY, {"jobLocation": place("Quận Hải Châu", "Đà Nẵng")}) == "Quận Hải Châu, Đà Nẵng"


def test_location_all_placeholders_falls_back_to_html():
    jp = {"jobLocation": [place("Not Available", "Not Available")]}
    assert extract_location(EMPTY, jp) is None


def test_location_normalizes_to_city():
    from src.cleaner.location import normalize_location
    jp = {"jobLocation": [place("Not Available", "Hà Nội")]}
    assert normalize_location(extract_location(EMPTY, jp)) == ("Hà Nội", [])


def test_experience_months_from_jsonld():
    jp = {"experienceRequirements": {"@type": "OccupationalExperienceRequirements", "monthsOfExperience": 37}}
    assert extract_raw_experience(EMPTY, jp) == "37 months"


def test_experience_no_requirements_string_kept():
    assert extract_raw_experience(EMPTY, {"experienceRequirements": "No requirements"}) == "No requirements"


def test_experience_rejects_work_mode_and_missing():
    assert extract_raw_experience(EMPTY, {"experienceRequirements": "At office"}) is None
    assert extract_raw_experience(EMPTY, {}) is None
