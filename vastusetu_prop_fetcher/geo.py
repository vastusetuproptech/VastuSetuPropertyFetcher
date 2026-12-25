"""City/state lookup. Add missing cities to STATES to make them available."""
import re

STATES = {
    "Maharashtra": ["Mumbai", "Navi Mumbai", "Thane", "Pune", "Nagpur", "Nashik", "Aurangabad", "Kolhapur", "Solapur", "Satara"],
    "Karnataka": ["Bangalore", "Mysore", "Mangalore", "Hubli", "Belgaum"],
    "Gujarat": ["Ahmedabad", "Gandhinagar", "Surat", "Vadodara", "Rajkot"],
    "Tamil Nadu": ["Chennai", "Coimbatore", "Madurai", "Trichy", "Salem"],
    "Telangana": ["Hyderabad", "Secunderabad", "Warangal"],
    "Andhra Pradesh": ["Visakhapatnam", "Vijayawada", "Guntur", "Tirupati"],
    "Haryana": ["Gurgaon", "Faridabad", "Sonipat", "Panipat", "Panchkula"],
    "Delhi": ["New Delhi"],
    "Uttar Pradesh": ["Noida", "Greater Noida", "Ghaziabad", "Lucknow", "Kanpur", "Agra", "Varanasi"],
    "Rajasthan": ["Jaipur", "Jodhpur", "Udaipur", "Kota"],
    "West Bengal": ["Kolkata", "Howrah", "Durgapur", "Siliguri"],
    "Kerala": ["Kochi", "Trivandrum", "Thrissur", "Kozhikode"],
    "Madhya Pradesh": ["Indore", "Bhopal", "Gwalior", "Jabalpur"],
    "Punjab": ["Mohali", "Ludhiana", "Zirakpur", "Amritsar", "Jalandhar"],
    "Chandigarh": ["Chandigarh"],
    "Odisha": ["Bhubaneswar", "Cuttack"],
    "Bihar": ["Patna"],
    "Jharkhand": ["Ranchi", "Jamshedpur"],
    "Chhattisgarh": ["Raipur"],
    "Uttarakhand": ["Dehradun", "Haridwar"],
    "Goa": ["Goa"],
    "Assam": ["Guwahati"],
}

ALIASES = {
    "bengaluru": "bangalore", "gurugram": "gurgaon", "delhi": "new-delhi", "bombay": "mumbai",
    "mysuru": "mysore", "vizag": "visakhapatnam", "cochin": "kochi", "calcutta": "kolkata",
    "thiruvananthapuram": "trivandrum", "baroda": "vadodara", "madras": "chennai",
    "chhatrapati-sambhajinagar": "aurangabad", "nasik": "nashik", "tiruchirappalli": "trichy",
}


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")


def city_key(name):
    key = slug(name)
    return ALIASES.get(key, key)


def state_of(city):
    for state, cities in STATES.items():
        if city_key(city) in (city_key(c) for c in cities):
            return state
    return None


def cities_in(state):
    for name, cities in STATES.items():
        if slug(name) == slug(state):
            return list(cities)
    return None
