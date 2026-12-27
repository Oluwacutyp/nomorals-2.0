"""Space observatory tests: injected rungs, local orbital math.

Fixtures mirror the live payload shapes probed 2026-12-26 from
CelesTrak / wheretheiss / Launch Library 2 / JPL CAD / SWPC /
Exoplanet Archive. Injected evidence must always read
"injected_fixture", never "live".
"""

import math
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from enum import Enum

from nomorals.tools.space_observatory import (
    ACTIONS, SATELLITE_ALIASES, _fetch_json,
    kepler_eccentric_anomaly, moon_state, parse_ask,
    planet_state, propagate_iss, space_observatory)

NOW = datetime(2026, 12, 26, 6, 0, tzinfo=timezone.utc).timestamp()

ELEMENTS = [{
    "OBJECT_NAME": "ISS (ZARYA)", "OBJECT_ID": "1998-067A",
    "EPOCH": "2026-12-25T16:51:43.133184",
    "MEAN_MOTION": 15.4999616, "ECCENTRICITY": 0.0006647,
    "INCLINATION": 51.6324, "RA_OF_ASC_NODE": 72.1812,
    "ARG_OF_PERICENTER": 167.1757, "MEAN_ANOMALY": 192.9402,
    "NORAD_CAT_ID": 25544,
}]
ISS_FIX = {"name": "iss", "id": 25544, "latitude": -1.5835,
           "longitude": 65.6190, "altitude": 413.27,
           "velocity": 27600.0, "visibility": "daylight",
           "footprint": 4473.08, "timestamp": 1798264880}
LAUNCHES = {"count": 469, "next": None, "results": [
    {"id": "517a5db1", "name": "Long March 4B | Unknown Payload",
     "status": {"id": 1, "name": "Go for Launch", "abbrev": "Go"},
     "net": "2026-12-26T11:40:00Z",
     "net_precision": {"id": 2, "name": "Hour", "abbrev": "HR"},
     "lsp_name": "China Aerospace Science and Technology "
                 "Corporation",
     "mission": "Unknown Payload", "mission_type": "Unknown",
     "pad": "Launch Area 94 (SLS-2 / 603)",
     "location": "Jiuquan Satellite Launch Center, People's "
                 "Republic of China",
     "orbit": None, "window_start": "2026-12-26T11:32:00Z",
     "window_end": "2026-12-26T11:54:00Z"},
    {"id": "abc", "name": "Falcon 9 | Starlink",
     "status": {"id": 1, "name": "Go for Launch"},
     "net": "2026-12-27T01:00:00Z",
     "net_precision": {"name": "Minute"},
     "lsp_name": "SpaceX", "mission": "Starlink",
     "mission_type": "Communications", "pad": "SLC-40",
     "location": "Cape Canaveral, FL, USA", "orbit": "LEO",
     "window_start": "2026-12-27T01:00:00Z",
     "window_end": "2026-12-27T05:00:00Z"},
]}
NEO = {"signature": {"source": "NASA/JPL SBDB Close Approach "
                               "Data API", "version": "1.5"},
       "count": 2, "total": 12,
       "fields": ["des", "orbit_id", "jd", "cd", "dist",
                  "dist_min", "dist_max", "v_rel", "v_inf",
                  "t_sigma_f", "h"],
       "data": [
           ["2026 YE1", "2", "2461400.701", "2026-Dec-26 04:50",
            "0.0479754", "0.0477460", "0.0482050", "4.8358",
            "4.8243", "00:05", "25.698"],
           ["2026 YP", "3", "2461401.920", "2026-Dec-27 10:05",
            "0.0100000", "0.0099000", "0.0101000", "9.5",
            "9.4", "00:01", "22.0"],
       ]}
KP = [{"time_tag": "2026-12-26T00:00:00", "Kp": 2.33,
       "a_running": 9, "station_count": 8},
      {"time_tag": "2026-12-26T03:00:00", "Kp": 1.0,
       "a_running": 4, "station_count": 8}]
KP_FORECAST = [
    {"time_tag": "2026-12-26T03:00:00", "kp": 1.0,
     "observed": "observed", "noaa_scale": None},
    {"time_tag": "2026-12-26T06:00:00", "kp": 5.33,
     "observed": "predicted", "noaa_scale": "G1"},
    {"time_tag": "2026-12-26T09:00:00", "kp": 4.0,
     "observed": "predicted", "noaa_scale": None}]
WIND = [{"proton_speed": 476, "time_tag": "2026-12-26T05:56:00Z"}]
MAG = [{"bt": 3, "bz_gsm": -2, "time_tag": "2026-12-26T05:56:00Z"}]
ALERTS = [{"product_id": "EF3A",
           "issue_datetime": "2026-12-26 05:01:35.787",
           "message": "Space Weather Message Code: ALTEF3\r\n"
                      "Serial Number: 3793\r\n"
                      "Issue Time: 2026 Dec 26 0501 UTC\r\n\r\n"
                      "CONTINUED ALERT: Electron 2MeV Integral "
                      "Flux exceeded 1,000pfu\r\n"
                      "Continuation of Serial Number: 3792\n"
                      "Begin Time: 2026 Dec 24 1830 UTC"},
          {"product_id": "K06W",
           "issue_datetime": "2026-12-26 04:00:00.000",
           "message": "Space Weather Message Code: WARK06\n"
                      "Serial Number: 12\n"
                      "Issue Time: 2026 Dec 26 0400 UTC\n\n"
                      "WARNING: Geomagnetic K-index of 6 "
                      "expected\n"
                      "Valid From: 2026 Dec 26 0600 UTC\n"
                      "Valid To: 2026 Dec 26 1200 UTC\n"
                      "Warning Condition: Onset\n"
                      "Noaa Scale: G2 - Moderate\n"
                      "Active Warning: YES"},
          {"product_id": "WATA20",
           "issue_datetime": "2026-12-25 20:00:00.000",
           "message": "Space Weather Message Code: WATA20\n"
                      "Serial Number: 99\n"
                      "Issue Time: 2026 Dec 25 2000 UTC\n\n"
                      "WATCH: Geomagnetic Storm Category G3 "
                      "Predicted\n"
                      "Noaa Scale: G3 - Strong"},
          {"product_id": "SUMS01",
           "issue_datetime": "2026-12-01 00:00:00.000",
           "message": "Space Weather Message Code: SUMS01\n"
                      "Serial Number: 7\n"
                      "Issue Time: 2026 Dec 01 0000 UTC\n\n"
                      "SUMMARY: old event outside window"},
          {"product_id": "BROKEN"}]
EXOPLANETS = [
    {"pl_name": "TRAPPIST-1 e", "hostname": "TRAPPIST-1",
     "disc_year": 2017, "discoverymethod": "Transit",
     "pl_orbper": 6.101, "pl_rade": 0.92, "pl_bmasse": 0.692,
     "sy_dist": 12.43},
    {"pl_name": "HD 120056 b", "hostname": "HD 120056",
     "disc_year": 2026, "discoverymethod": "Radial Velocity",
     "pl_orbper": 324.5, "pl_rade": 12.5, "pl_bmasse": None,
     "sy_dist": 95.5659},
]


HST_ELEMENTS = [{
    "OBJECT_NAME": "HST", "OBJECT_ID": "1990-037B",
    "EPOCH": "2026-12-25T15:08:28.828608",
    "MEAN_MOTION": 15.3268929, "ECCENTRICITY": 0.0002354,
    "INCLINATION": 28.4712, "RA_OF_ASC_NODE": 210.1832,
    "ARG_OF_PERICENTER": 109.3769, "MEAN_ANOMALY": 250.7082,
    "NORAD_CAT_ID": 20580, "CLASSIFICATION_TYPE": "U",
    "ELEMENT_SET_NO": 999, "MEAN_MOTION_DOT": 3.093e-05,
}]
GEO_ELEMENTS = [{
    "OBJECT_NAME": "GOES 16", "OBJECT_ID": "2016-071A",
    "EPOCH": "2026-12-26T00:00:00",
    "MEAN_MOTION": 1.0027, "ECCENTRICITY": 0.0002,
    "INCLINATION": 0.05, "RA_OF_ASC_NODE": 80.0,
    "ARG_OF_PERICENTER": 0.0, "MEAN_ANOMALY": 10.0,
    "NORAD_CAT_ID": 41866,
}]
LAUNCH_UUID = "517a5db1-1234-4abc-8def-0123456789ab"
LAUNCH_DETAIL = {
    "id": LAUNCH_UUID,
    "name": "Long March 4B | Unknown Payload",
    "status": {"id": 1, "name": "Go for Launch",
               "description": "Current T-0 confirmed"},
    "net": "2026-12-26T11:40:00Z",
    "net_precision": {"id": 2, "name": "Hour"},
    "window_start": "2026-12-26T11:32:00Z",
    "window_end": "2026-12-26T11:54:00Z",
    "probability": 90, "weather_concerns": None,
    "holdreason": "", "failreason": "", "inhold": False,
    "tbdtime": False, "tbddate": False,
    "launch_service_provider": {
        "name": "China Aerospace Science and Technology "
                "Corporation", "type": "Government"},
    "rocket": {"configuration": {
        "name": "Long March 4B", "full_name": "Long March 4B",
        "variant": "", "family": "Long March",
        "manufacturer": {"name": "CASC"}}},
    "mission": {"name": "Unknown Payload", "type": "Unknown",
                "description": "x" * 1500,
                "orbit": {"name": "Sun-Synchronous Orbit",
                          "abbrev": "SSO"}},
    "pad": {"name": "Launch Area 94 (SLS-2 / 603)",
            "latitude": "40.960554", "longitude": "100.291273",
            "location": {"name": "Jiuquan Satellite Launch "
                                 "Center",
                         "country_code": "CHN"}},
    "vidURLs": [{"url": f"https://example.invalid/v{i}",
                 "title": f"cast {i}"} for i in range(7)],
    "infoURLs": [{"url": "https://example.invalid/info",
                  "title": "info"}],
}


PEOPLE = {"count": 12, "next": None, "results": [
    {"id": 1, "name": "Ada Example",
     "status": {"id": 1, "name": "Active"},
     "type": {"id": 1, "name": "Government"},
     "agency": {"name": "NASA", "abbrev": "NASA"},
     "nationality": [{"name": "American"}],
     "in_space": True, "flights_count": 3,
     "landings_count": 2,
     "first_flight": "2020-05-30T19:22:00Z",
     "last_flight": "2026-01-15T00:00:00Z",
     "time_in_space": "P400DT12H",
     "eva_time": "2 days, 3:00:00",
     "bio": "b" * 400, "wiki": "https://example.invalid/ada"},
    {"id": 2, "name": "Boris Example",
     "status": "Active", "type": "Government",
     "agency": {"name": "Roscosmos", "abbrev": "RFSA"},
     "nationality": "Russian", "in_space": True,
     "flights_count": 1, "landings_count": 0,
     "first_flight": None, "last_flight": None,
     "time_in_space": "not-a-duration", "eva_time": None,
     "bio": None, "wiki": None},
    {"id": 3, "name": "Chen Example",
     "status": {"name": "Active"},
     "type": {"name": "Government"},
     "agency": {"name": "CNSA", "abbrev": "CNSA"},
     "nationality": ["Chinese"], "in_space": False,
     "flights_count": 2, "landings_count": 1,
     "time_in_space": "P1Y", "eva_time": 86400,
     "bio": "short", "wiki": None},
    {"id": 4, "name": None},
]}
STATIONS = {"count": 2, "next": None, "results": [
    {"id": 2, "name": "Mir Example",
     "status": {"name": "Deorbited"},
     "type": {"name": "Government"},
     "founded": "1986-02-20T00:00:00Z",
     "deorbited": "2001-03-23T00:00:00Z",
     "owners": [{"name": "Roscosmos"}],
     "active_expeditions": [],
     "description": "d" * 600},
    {"id": 1, "name": "ISS Example",
     "status": {"name": "Active"},
     "type": {"name": "Government"},
     "founded": "1998-11-20T00:00:00Z",
     "deorbited": None, "orbit": {"name": "LEO"},
     "owners": [{"name": "NASA"}, {"name": "ESA"}],
     "active_expeditions": [{"name": "Expedition 99"}],
     "description": "station"},
]}

COMETS = {"signature": {"source": "NASA/JPL SBDB Close "
                                   "Approach Data API",
                        "version": "1.5"},
          "count": 2, "total": 2,
          "fields": ["des", "orbit_id", "jd", "cd", "dist",
                     "dist_min", "dist_max", "v_rel", "v_inf",
                     "t_sigma_f", "h", "fullname"],
          "data": [
              ["2020 G1", "11", "2461436.445",
               "2027-Jan-30 22:41", "0.4660401",
               "0.4596295", "0.4726676", "23.0633",
               "23.0631", "3_04:06", None,
               "     P/2020 G1 (Pimentel)"],
              ["C/2026 A1", "4", "2461405.5",
               "2026-Dec-31 00:00", "0.1000000",
               "0.0990000", "0.1010000", "31.5", "31.4",
               "00:12", "18.5", "C/2026 A1 (Example)"],
              ["malformed-row"],
          ]}
LAUNCH_WINDOWS = {"count": 469, "next": None, "results": [
    {"id": "win-open", "name": "Electron | Example",
     "status": {"name": "Go for Launch"},
     "net": "2026-12-26T06:30:00Z",
     "net_precision": {"name": "Minute"},
     "window_start": "2026-12-26T05:00:00Z",
     "window_end": "2026-12-26T07:00:00Z",
     "probability": 80,
     "weather_concerns": "Cumulus cloud rule",
     "holdreason": "", "failreason": "", "inhold": False,
     "tbdtime": False, "tbddate": False,
     "launch_service_provider": {"name": "Rocket Lab",
                                 "type": "Commercial"},
     "rocket": {"configuration": {
         "name": "Electron", "full_name": "Electron"}},
     "mission": {"name": "Example", "type": "Earth Science",
                 "orbit": {"name": "SSO"}},
     "pad": {"name": "LC-1", "latitude": "-39.26",
             "longitude": "177.86",
             "location": {"name": "Mahia",
                          "country_code": "NZL"}}},
    {"id": "win-inst", "name": "Falcon 9 | Starlink",
     "status": {"name": "Go for Launch"},
     "net": "2026-12-27T01:00:00Z",
     "net_precision": {"name": "Second"},
     "window_start": "2026-12-27T01:00:00Z",
     "window_end": "2026-12-27T01:00:00Z",
     "probability": None, "weather_concerns": None,
     "holdreason": None, "failreason": None,
     "inhold": False, "tbdtime": False, "tbddate": False,
     "launch_service_provider": {"name": "SpaceX",
                                 "type": "Commercial"},
     "rocket": {"configuration": {
         "name": "Falcon 9", "full_name": "Falcon 9 Block 5"}},
     "mission": {"name": "Starlink",
                 "type": "Communications",
                 "orbit": {"name": "LEO"}},
     "pad": {"name": "SLC-40", "latitude": "28.56",
             "longitude": "-80.58",
             "location": {"name": "Cape Canaveral",
                          "country_code": "USA"}}},
    {"id": "win-coarse", "name": "Ariane 6 | TBD Payload",
     "status": {"name": "TBD"},
     "net": "2027-01-15T00:00:00Z",
     "net_precision": {"name": "Month"},
     "window_start": "2027-01-01T00:00:00Z",
     "window_end": "2027-01-31T00:00:00Z",
     "probability": None, "weather_concerns": None,
     "tbdtime": True, "tbddate": True,
     "launch_service_provider": {"name": "Arianespace"},
     "rocket": {"configuration": {"name": "Ariane 6"}},
     "mission": {"name": "TBD Payload"},
     "pad": {"name": "ELA-4",
             "location": {"name": "Kourou",
                          "country_code": "GUF"}}},
    {"id": "win-nameless", "name": None},
]}

TIANGONG_ELEMENTS = [{
    "OBJECT_NAME": "CSS (TIANHE)", "OBJECT_ID": "2021-035A",
    "EPOCH": "2026-12-25T16:00:00",
    "MEAN_MOTION": 15.6, "ECCENTRICITY": 0.0005,
    "INCLINATION": 41.5, "RA_OF_ASC_NODE": 40.0,
    "ARG_OF_PERICENTER": 90.0, "MEAN_ANOMALY": 200.0,
    "NORAD_CAT_ID": 48274,
}]
SBDB_APOPHIS = {
    "signature": {"source": "NASA/JPL Small-Body Database",
                  "version": "1.3"},
    "object": {"des": "99942", "fullname": "99942 Apophis "
               "(2004 MN4)", "shortname": "99942 Apophis",
               "kind": "an", "prefix": None,
               "spkid": "20099942", "orbit_id": "220",
               "neo": True, "pha": True,
               "orbit_class": {"code": "ATE",
                               "name": "Aten"}},
    "orbit": {"epoch": "2461200.5", "moid": "0.00029",
              "first_obs": "2004-03-15",
              "last_obs": "2025-01-01",
              "elements": [
                  {"name": "e", "value": "0.191",
                   "sigma": "1.8e-09", "units": None,
                   "title": "eccentricity"},
                  {"name": "a", "value": "0.922",
                   "sigma": "1.6e-09", "units": "au",
                   "title": "semi-major axis"}]},
    "phys_par": [
        {"name": "H", "value": "19.09", "sigma": "0.19",
         "units": None, "title": "absolute magnitude"},
        {"name": "diameter", "value": "0.34",
         "sigma": "0.04", "units": "km",
         "title": "diameter"}],
}
SBDB_AMBIGUOUS = {"list": [{"name": "2026 AA"},
                           {"name": "2026 AB"}]}
SOLAR_WIND = [
    ["time_tag", "speed", "density", "temperature", "bx",
     "by", "bz", "bt", "vx", "vy", "vz",
     "propagated_time_tag"],
    ["2026-12-26T00:00:00Z", 400.0, 5.0, 80000.0, 1.0, 2.0,
     3.0, 3.7, -400.0, 0.0, 0.0, "2026-12-26T00:40:00Z"],
    ["2026-12-26T05:00:00Z", 520.0, 2.0, 120000.0, -1.0,
     3.0, -6.5, 7.2, -520.0, 10.0, 20.0,
     "2026-12-26T05:35:00Z"],
    ["2026-12-26T05:30:00Z", None, 1.5, None, 0.5, 1.0,
     -2.0, 2.3, None, None, None, "2026-12-26T06:05:00Z"],
    ["bad-row"],
]

CLOSE_DETAIL = {
    "signature": {"source": "NASA/JPL SBDB Close Approach "
                             "Data API", "version": "1.5"},
    "count": 2, "total": 2,
    "fields": ["des", "orbit_id", "jd", "cd", "dist",
               "dist_min", "dist_max", "v_rel", "v_inf",
               "t_sigma_f", "h", "fullname"],
    "data": [
        ["99942", "220", "2462240.4", "2029-Apr-13 21:46",
         "0.0002541", "0.0002539", "0.0002543", "7.42",
         "5.87", "00:01", "19.09",
         "     99942 Apophis (2004 MN4)"],
        ["99942", "220", "2461405.5", "2026-Dec-31 00:00",
         "0.1000000", "0.0990000", "0.1010000", "9.5",
         "9.4", "00:12", "19.09",
         "     99942 Apophis (2004 MN4)"],
        ["malformed-row"],
    ]}
FLARES = [
    {"time_tag": "2026-12-25T05:00:00Z", "satellite": 18,
     "flux": 2.0e-6, "observed_flux": 2.1e-6,
     "energy": "0.1-0.8nm"},
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 18,
     "flux": 3.2e-6, "observed_flux": 3.3e-6,
     "energy": "0.1-0.8nm"},
    {"time_tag": "2026-12-26T05:00:00Z", "satellite": 18,
     "flux": 1.5e-5, "observed_flux": None,
     "energy": "0.1-0.8nm"},
    {"time_tag": "2026-12-26T05:30:00Z", "satellite": 18,
     "flux": 8.0e-8, "observed_flux": 8.0e-8,
     "energy": "0.05-0.4nm"},
    {"time_tag": "bad", "satellite": 18, "flux": None,
     "energy": "0.1-0.8nm"},
    "malformed",
]
SAT_SEARCH = [
    {"OBJECT_NAME": "STARLINK-1007", "OBJECT_ID": "2019-074A",
     "EPOCH": "2026-12-26T00:00:00", "MEAN_MOTION": 15.06,
     "ECCENTRICITY": 0.0001, "INCLINATION": 53.05,
     "RA_OF_ASC_NODE": 10.0, "ARG_OF_PERICENTER": 90.0,
     "MEAN_ANOMALY": 0.0, "NORAD_CAT_ID": 44713,
     "CLASSIFICATION_TYPE": "U"},
    {"OBJECT_NAME": "STARLINK-1008", "OBJECT_ID": "2019-074B",
     "EPOCH": "2026-12-26T00:00:00", "MEAN_MOTION": 15.06,
     "ECCENTRICITY": 0.0002, "INCLINATION": 53.05,
     "RA_OF_ASC_NODE": 20.0, "ARG_OF_PERICENTER": 90.0,
     "MEAN_ANOMALY": 10.0, "NORAD_CAT_ID": 44714,
     "CLASSIFICATION_TYPE": "U"},
    {"OBJECT_NAME": "BROKEN"},
]


PROTONS = [
    {"time_tag": "2026-12-25T05:00:00Z", "satellite": 18,
     "flux": 50.0, "energy": ">=10 MeV"},
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 18,
     "flux": 12.0, "energy": ">=10 MeV"},
    {"time_tag": "2026-12-26T05:00:00Z", "satellite": 18,
     "flux": 150.0, "energy": ">=10 MeV"},
    {"time_tag": "2026-12-26T05:30:00Z", "satellite": 18,
     "flux": 0.4, "energy": ">=100 MeV"},
    {"time_tag": "bad", "satellite": 18, "flux": None,
     "energy": ">=10 MeV"},
    "malformed",
]
SOLAR_REGIONS = [
    {"observed_date": "2026-12-25", "region": 4590,
     "latitude": 5, "longitude": -20, "location": "N05W20",
     "carrington_longitude": 200, "area": 500,
     "spot_class": "Dki", "extent": 10, "number_spots": 9,
     "mag_class": "Beta", "c_xray_events": 2,
     "m_xray_events": 1, "x_xray_events": 0,
     "c_flare_probability": 50, "m_flare_probability": 10,
     "x_flare_probability": 1, "proton_probability": 5,
     "first_date": "2026-12-20T00:00:00"},
    {"observed_date": "2026-12-26", "region": 4597,
     "latitude": -9, "longitude": 37, "location": "S09E37",
     "carrington_longitude": 190, "area": 30,
     "spot_class": None, "extent": 5, "number_spots": 3,
     "mag_class": None, "c_xray_events": 0,
     "m_xray_events": 0, "x_xray_events": 0,
     "c_flare_probability": 0, "m_flare_probability": 0,
     "x_flare_probability": 0, "proton_probability": 0,
     "first_date": "2026-12-24T05:06:27"},
    {"observed_date": "2026-12-26", "region": 4598,
     "latitude": 12, "longitude": -5, "location": "N12W05",
     "carrington_longitude": 230, "area": 240,
     "spot_class": "Eki", "extent": 12, "number_spots": 14,
     "mag_class": "Beta-Gamma", "c_xray_events": 3,
     "m_xray_events": 1, "x_xray_events": 0,
     "c_flare_probability": 60, "m_flare_probability": 20,
     "x_flare_probability": 5, "proton_probability": 10,
     "first_date": "2026-12-22T00:00:00"},
    {"observed_date": "2026-12-26", "region": "broken"},
    "malformed",
]
SAT_GROUP = [
    {"OBJECT_NAME": "ISS (ZARYA)", "OBJECT_ID": "1998-067A",
     "EPOCH": "2026-12-26T00:00:00", "MEAN_MOTION": 15.5,
     "ECCENTRICITY": 0.0007, "INCLINATION": 51.63,
     "RA_OF_ASC_NODE": 10.0, "ARG_OF_PERICENTER": 90.0,
     "MEAN_ANOMALY": 0.0, "NORAD_CAT_ID": 25544,
     "CLASSIFICATION_TYPE": "U"},
    {"OBJECT_NAME": "TIANGONG", "OBJECT_ID": "2021-035A",
     "EPOCH": "2026-12-25T00:00:00", "MEAN_MOTION": 15.6,
     "ECCENTRICITY": 0.0005, "INCLINATION": 41.47,
     "RA_OF_ASC_NODE": 20.0, "ARG_OF_PERICENTER": 90.0,
     "MEAN_ANOMALY": 10.0, "NORAD_CAT_ID": 48274,
     "CLASSIFICATION_TYPE": "U"},
    {"OBJECT_NAME": "BROKEN"},
]


ELECTRONS = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 19,
     "flux": 500.0, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-26T05:00:00Z", "satellite": 19,
     "flux": 1500.0, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-26T05:30:00Z", "satellite": 19,
     "flux": 2500.0, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-20T05:30:00Z", "satellite": 19,
     "flux": 9000.0, "energy": ">=2 MeV"},
    {"time_tag": "broken", "satellite": 19,
     "flux": 10.0, "energy": ">=2 MeV"},
    "malformed",
]
DST = [
    {"time_tag": "2026-12-25T06:00:00", "dst": -10},
    {"time_tag": "2026-12-26T00:00:00", "dst": -80},
    {"time_tag": "2026-12-26T03:00:00", "dst": -120},
    {"time_tag": "2026-12-26T05:00:00", "dst": -45},
    {"time_tag": "2026-12-10T05:00:00", "dst": -300},
    {"time_tag": "broken", "dst": -5},
    "malformed",
]
FIREBALLS = {
    "signature": {"version": "1.2",
                  "source": "NASA/JPL Fireball Data API"},
    "count": "3",
    "fields": ["date", "energy", "impact-e", "lat",
               "lat-dir", "lon", "lon-dir", "alt", "vel"],
    "data": [
        ["2026-10-04 03:14:45", "5.4", "0.18", "41.8",
         "S", "173.1", "W", "26.9", "13.8"],
        ["2026-12-20 11:26:13", "20.0", "0.9", "10.0",
         "N", "20.0", "E", "37.0", None],
        ["2020-01-01 00:00:00", "100.0", "5.0", "0.2",
         "S", "129.6", "W", "70.0", None],
        ["broken"],
    ],
}

MAGNETOMETER = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 19,
     "He": 30.0, "Hp": 70.0, "Hn": -5.0, "total": 80.0,
     "arcjet_flag": False},
    {"time_tag": "2026-12-26T05:00:00Z", "satellite": 19,
     "He": 32.0, "Hp": 72.0, "Hn": -4.0, "total": 90.0,
     "arcjet_flag": True},
    {"time_tag": "2026-12-26T05:30:00Z", "satellite": 19,
     "He": 31.0, "Hp": 71.0, "Hn": -6.0, "total": 100.0,
     "arcjet_flag": "yes"},
    {"time_tag": "2026-12-20T05:30:00Z", "satellite": 19,
     "He": 1.0, "Hp": 1.0, "Hn": 1.0, "total": 999.0,
     "arcjet_flag": False},
    {"time_tag": "broken", "satellite": 19, "total": 10.0},
    "malformed",
]
RADIO_FLUX = [
    {"time_tag": "2026-12-25T17:00:00", "frequency": 2800,
     "flux": 90.0, "reporting_schedule": "Morning",
     "ninety_day_mean": None},
    {"time_tag": "2026-12-25T20:00:00", "frequency": 2800,
     "flux": 100.0, "reporting_schedule": "Noon",
     "ninety_day_mean": 110.0},
    {"time_tag": "2026-12-25T22:00:00", "frequency": 2800,
     "flux": 110.0, "reporting_schedule": "Afternoon",
     "ninety_day_mean": None},
    {"time_tag": "2026-11-01T20:00:00", "frequency": 2800,
     "flux": 200.0, "reporting_schedule": "Noon",
     "ninety_day_mean": 120.0},
    {"time_tag": "2026-12-25T21:00:00", "frequency": 1415,
     "flux": 50.0, "reporting_schedule": "Noon",
     "ninety_day_mean": None},
    "malformed",
]
NOAA_SCALES = {
    "-1": {"DateStamp": "2026-12-25", "TimeStamp": "06:00:00",
           "R": {"Scale": "1", "Text": "minor",
                 "MinorProb": None, "MajorProb": None},
           "S": {"Scale": "0", "Text": "none", "Prob": None},
           "G": {"Scale": "2", "Text": "moderate"}},
    "0": {"DateStamp": "2026-12-26", "TimeStamp": "06:00:00",
          "R": {"Scale": "0", "Text": "none",
                "MinorProb": None, "MajorProb": None},
          "S": {"Scale": "0", "Text": "none", "Prob": None},
          "G": {"Scale": "1", "Text": "minor"}},
    "1": {"DateStamp": "2026-12-26", "TimeStamp": "06:00:00",
          "R": {"Scale": None, "Text": None,
                "MinorProb": "10", "MajorProb": "1"},
          "S": {"Scale": None, "Text": None, "Prob": "5"},
          "G": {"Scale": "3", "Text": "strong"}},
    "2": {"DateStamp": "2026-12-27", "TimeStamp": "00:00:00",
          "R": {"Scale": None, "Text": None,
                "MinorProb": "20", "MajorProb": "5"},
          "S": {"Scale": None, "Text": None, "Prob": "10"},
          "G": {"Scale": "2", "Text": "moderate"}},
    "bogus": {"DateStamp": "x"},
}

DIFF_PROTONS = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 18,
     "flux": 1.0, "energy": "1020-1860 keV", "yaw_flip": 0,
     "channel": "P1"},
    {"time_tag": "2026-12-26T05:00:00Z", "satellite": 18,
     "flux": 3.0, "energy": "1020-1860 keV", "yaw_flip": 1,
     "channel": "P1"},
    {"time_tag": "2026-12-26T05:30:00Z", "satellite": 18,
     "flux": 2.0, "energy": "1900-2300 keV",
     "yaw_flip": "yes", "channel": "P2A"},
    {"time_tag": "2026-12-20T05:30:00Z", "satellite": 18,
     "flux": 99.0, "energy": "1020-1860 keV", "yaw_flip": 0,
     "channel": "P1"},
    {"time_tag": "broken", "satellite": 18, "flux": 1.0,
     "channel": "P1"},
    "malformed",
]
DIFF_ELECTRONS = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 19,
     "flux": 100.0, "energy": "134 keV"},
    {"time_tag": "2026-12-26T05:00:00Z", "satellite": 19,
     "flux": 300.0, "energy": "134 keV"},
    {"time_tag": "2026-12-26T05:30:00Z", "satellite": 19,
     "flux": 200.0, "energy": "865 keV"},
    {"time_tag": "2026-12-20T05:30:00Z", "satellite": 19,
     "flux": 999.0, "energy": "134 keV"},
    "malformed",
]
KP_MINUTE = [
    {"time_tag": "2026-12-26T05:00:00", "kp_index": 1,
     "estimated_kp": 1.0, "kp": "1Z"},
    {"time_tag": "2026-12-26T05:30:00", "kp_index": 5,
     "estimated_kp": 5.33, "kp": "5P"},
    {"time_tag": "2026-12-26T05:59:00", "kp_index": True,
     "estimated_kp": 2.67, "kp": "3M"},
    {"time_tag": "2026-12-25T05:59:00", "kp_index": 9,
     "estimated_kp": 9.0, "kp": "9Z"},
    "malformed",
]

XRAY_FLARE_LATEST = [
    {"time_tag": "2026-12-26T05:49:00Z", "satellite": 18,
     "current_class": "B6.1", "current_ratio": 0.044,
     "current_int_xrlong": 0.00073,
     "begin_time": "2026-12-25T21:27:00Z",
     "begin_class": "B4.4",
     "max_time": "2026-12-25T21:39:00Z",
     "max_class": "B7.2", "max_xrlong": 7.2e-07,
     "end_time": "2026-12-25T21:45:00Z",
     "max_ratio_time": "2026-12-25T21:29:51Z",
     "max_ratio": 0.468, "end_class": "B5.8"},
    "malformed",
]
SOLAR_CYCLE_OBSERVED = [
    {"time-tag": "1749-01", "ssn": 96.7,
     "smoothed_ssn": -1.0, "observed_swpc_ssn": -1.0,
     "smoothed_swpc_ssn": -1.0, "f10.7": -1.0,
     "smoothed_f10.7": -1.0},
    {"time-tag": "2026-11", "ssn": 80.0,
     "smoothed_ssn": 90.0, "observed_swpc_ssn": 81.0,
     "smoothed_swpc_ssn": 91.0, "f10.7": 120.0,
     "smoothed_f10.7": 130.0},
    {"time-tag": "2026-12", "ssn": 70.0,
     "smoothed_ssn": -1.0, "observed_swpc_ssn": 71.0,
     "smoothed_swpc_ssn": -1.0, "f10.7": 110.0,
     "smoothed_f10.7": -1.0},
    "malformed",
]
SOLAR_CYCLE_PREDICTED = [
    {"time-tag": "2026-06", "predicted_ssn": 84.5,
     "high25_ssn": 89.7, "high_ssn": 92.4,
     "high75_ssn": 97.4, "low25_ssn": 79.8,
     "low_ssn": 74.8, "low75_ssn": 70.0,
     "predicted_f10.7": 128.1, "high25_f10.7": 132.0,
     "high_f10.7": 134.0, "high75_f10.7": 137.8,
     "low25_f10.7": 124.7, "low_f10.7": 120.9,
     "low75_f10.7": 117.5},
    {"time-tag": "2026-07", "predicted_ssn": 90.0,
     "high_ssn": 100.0, "low_ssn": 80.0,
     "predicted_f10.7": 135.0, "high_f10.7": 145.0,
     "low_f10.7": 125.0},
    "malformed",
]

AURORA_OVATION = {
    "Observation Time": "2026-12-26T07:57:00Z",
    "Forecast Time": "2026-12-26T08:55:00Z",
    "Data Format": "[Longitude, Latitude, Aurora]",
    "type": "MultiPoint",
    "coordinates": [[0, -90, 2], [10, 65, 22],
                    [20, 70, 55], [30, 60, 10],
                    "malformed", [40, 999, 5]],
}
XRAY_FLARES_7DAY = [
    {"time_tag": "2026-12-21T17:12:00Z",
     "begin_time": "2026-12-21T17:12:00Z",
     "begin_class": "B1.7",
     "max_time": "2026-12-21T17:20:00Z",
     "max_class": "B2.5", "max_xrlong": 2.5e-07,
     "max_ratio": None, "max_ratio_time": None,
     "current_int_xrlong": 0.00032,
     "end_time": "2026-12-21T17:34:00Z",
     "end_class": "B2.1", "satellite": 18},
    {"time_tag": "2026-12-25T21:27:00Z",
     "begin_time": "2026-12-25T21:27:00Z",
     "begin_class": "B4.4",
     "max_time": "2026-12-25T21:39:00Z",
     "max_class": "C1.0", "max_xrlong": 1.0e-06,
     "max_ratio": 0.468,
     "end_time": "2026-12-25T21:45:00Z",
     "end_class": "B5.8", "satellite": "18"},
    "malformed",
]
SOLAR_PROBABILITIES = [
    {"date": "2026-12-25T00:00:00", "c_class_1_day": 25,
     "c_class_2_day": 45, "c_class_3_day": 45,
     "m_class_1_day": 5, "m_class_2_day": 10,
     "m_class_3_day": 10, "x_class_1_day": 1,
     "x_class_2_day": 1, "x_class_3_day": 1,
     "10mev_protons_1_day": 1, "10mev_protons_2_day": 1,
     "10mev_protons_3_day": 1,
     "polar_cap_absorption": "green"},
    {"date": "2026-12-24T00:00:00", "c_class_1_day": 45,
     "c_class_2_day": 45, "c_class_3_day": 45,
     "m_class_1_day": 5, "m_class_2_day": 5,
     "m_class_3_day": 5, "x_class_1_day": 1,
     "x_class_2_day": 1, "x_class_3_day": 1,
     "10mev_protons_1_day": 1, "10mev_protons_2_day": 1,
     "10mev_protons_3_day": 1,
     "polar_cap_absorption": "green"},
    "malformed",
]

XRAY_FLARE_LATEST_SECONDARY = [
    {"time_tag": "2026-12-26T08:12:00Z", "satellite": 19,
     "current_class": "A0.0", "current_ratio": None,
     "current_int_xrlong": 0.000676,
     "begin_time": "2026-12-25T21:27:00Z",
     "begin_class": "B3.6",
     "max_time": "2026-12-25T21:39:00Z",
     "max_class": "B6.4", "max_xrlong": 6.47e-07,
     "end_time": "2026-12-25T21:46:00Z",
     "max_ratio_time": "2026-12-25T21:29:51Z",
     "max_ratio": 0.468, "end_class": "B4.9"},
    "malformed",
]
ELECTRON_FLUX_3DAY = [
    {"time_tag": "2026-12-23T08:15:00Z", "satellite": 19,
     "flux": 109.63, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-26T08:05:00Z", "satellite": "19",
     "flux": 1964.62, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-26T08:10:00Z", "satellite": 19,
     "flux": None, "energy": ">=2 MeV"},
    "malformed",
]
SOLAR_FLUX_10CM = [
    {"flux": 96, "time_tag": "2026-12-25T20:00:00"},
    {"flux": None, "time_tag": "2026-12-25T17:00:00"},
    "malformed",
]

PROTON_FLUX_3DAY = [
    {"time_tag": "2026-12-23T08:25:00Z", "satellite": 18,
     "flux": 0.948, "energy": ">=1 MeV"},
    {"time_tag": "2026-12-26T08:15:00Z", "satellite": 18,
     "flux": 12.5, "energy": ">=10 MeV"},
    {"time_tag": "2026-12-26T08:15:00Z", "satellite": "18",
     "flux": None, "energy": ">=60 MeV"},
    "malformed",
]
BOULDER_K_MINUTE = [
    {"time_tag": "2026-12-25T08:22:00", "k_index": 3.9},
    {"time_tag": "2026-12-26T08:17:00", "k_index": 5.5},
    {"time_tag": "2026-12-26T08:18:00", "k_index": None},
    "malformed",
]
ELECTRON_FLUX_SECONDARY = [
    {"time_tag": "2026-12-25T08:25:00Z", "satellite": 18,
     "flux": 203.3, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-26T08:15:00Z", "satellite": 18,
     "flux": 7071.34, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-26T08:20:00Z", "satellite": "18",
     "flux": None, "energy": ">=2 MeV"},
    "malformed",
]

PROTON_FLUX_SECONDARY = [
    {"time_tag": "2026-12-25T08:35:00Z", "satellite": 19,
     "flux": 4.297, "energy": ">=1 MeV"},
    {"time_tag": "2026-12-26T08:30:00Z", "satellite": 19,
     "flux": 12.5, "energy": ">=10 MeV"},
    {"time_tag": "2026-12-26T08:30:00Z", "satellite": "19",
     "flux": None, "energy": ">=60 MeV"},
    "malformed",
]
MAGNETOMETER_SECONDARY = [
    {"time_tag": "2026-12-25T08:34:00Z", "satellite": 18,
     "He": 5.29, "Hp": 64.38, "Hn": 13.43,
     "total": 65.99, "arcjet_flag": False},
    {"time_tag": "2026-12-26T08:30:00Z", "satellite": 18,
     "He": None, "Hp": 70.0, "Hn": 10.0,
     "total": 80.5, "arcjet_flag": True},
    {"time_tag": "2026-12-26T08:31:00Z", "satellite": "18",
     "He": 1.0, "Hp": 2.0, "Hn": 3.0,
     "total": None, "arcjet_flag": "yes"},
    "malformed",
]
XRAY_FLUX_SECONDARY = [
    {"time_tag": "2026-12-25T08:34:00Z", "satellite": 19,
     "flux": 1.0e-9, "observed_flux": 4.42e-8,
     "electron_correction": 6.73e-8,
     "energy": "0.05-0.4nm"},
    {"time_tag": "2026-12-26T08:30:00Z", "satellite": 19,
     "flux": 2.5e-6, "observed_flux": 2.6e-6,
     "electron_correction": 1.0e-7,
     "energy": "0.1-0.8nm"},
    {"time_tag": "2026-12-26T08:31:00Z", "satellite": "19",
     "flux": None, "observed_flux": None,
     "electron_correction": None,
     "energy": "0.05-0.4nm"},
    "malformed",
]

DIFFERENTIAL_ELECTRON_3DAY = [
    {"time_tag": "2026-12-23T08:50:00Z", "satellite": 19,
     "flux": 1755.93, "energy": "134 keV"},
    {"time_tag": "2026-12-26T08:30:00Z", "satellite": 19,
     "flux": 2500.5, "energy": "275 keV"},
    {"time_tag": "2026-12-26T08:31:00Z", "satellite": "19",
     "flux": None, "energy": "134 keV"},
    "malformed",
]
MAGNETOMETER_3DAY = [
    {"time_tag": "2026-12-23T08:44:00Z", "satellite": 19,
     "He": 22.85, "Hp": 90.69, "Hn": -4.66,
     "total": 93.64, "arcjet_flag": False},
    {"time_tag": "2026-12-26T08:30:00Z", "satellite": 19,
     "He": None, "Hp": 70.0, "Hn": 10.0,
     "total": 80.5, "arcjet_flag": True},
    {"time_tag": "2026-12-26T08:31:00Z", "satellite": "19",
     "He": 1.0, "Hp": 2.0, "Hn": 3.0,
     "total": None, "arcjet_flag": "yes"},
    "malformed",
]
DIFFERENTIAL_PROTON_SECONDARY = [
    {"time_tag": "2026-12-23T08:45:00Z", "satellite": 18,
     "flux": 0.00072, "energy": "1020-1860 keV",
     "yaw_flip": 0, "channel": "P1"},
    {"time_tag": "2026-12-26T08:30:00Z", "satellite": 18,
     "flux": 12.5, "energy": "1900-2300 keV",
     "yaw_flip": 1, "channel": "P2A"},
    {"time_tag": "2026-12-26T08:31:00Z", "satellite": "18",
     "flux": None, "energy": "1020-1860 keV",
     "yaw_flip": "0", "channel": "P1"},
    "malformed",
]

MAGNETOMETER_SECONDARY_3DAY = [
    {"time_tag": "2026-12-23T08:44:00Z", "satellite": 18,
     "He": 5.29, "Hp": 64.38, "Hn": 13.43,
     "total": 65.99, "arcjet_flag": False},
    {"time_tag": "2026-12-26T08:30:00Z", "satellite": 18,
     "He": None, "Hp": 70.0, "Hn": 10.0,
     "total": 93.64, "arcjet_flag": True},
    {"time_tag": "2026-12-26T08:31:00Z", "satellite": "18",
     "He": 1.0, "Hp": 2.0, "Hn": 3.0,
     "total": None, "arcjet_flag": "yes"},
    "malformed",
]
PROTON_FLUX_SECONDARY_3DAY = [
    {"time_tag": "2026-12-23T08:45:00Z", "satellite": 19,
     "flux": 4.297, "energy": ">=1 MeV"},
    {"time_tag": "2026-12-26T08:30:00Z", "satellite": 19,
     "flux": 12.5, "energy": ">=10 MeV"},
    {"time_tag": "2026-12-26T08:31:00Z", "satellite": "19",
     "flux": None, "energy": ">=60 MeV"},
    "malformed",
]
DIFFERENTIAL_ELECTRON_SECONDARY = [
    {"time_tag": "2026-12-25T08:45:00Z", "satellite": 19,
     "flux": 100.5, "energy": "275 keV"},
    {"time_tag": "2026-12-26T08:30:00Z", "satellite": 19,
     "flux": 2500.5, "energy": "865 keV"},
    {"time_tag": "2026-12-26T08:31:00Z", "satellite": "19",
     "flux": None, "energy": "275 keV"},
    "malformed",
]

ELECTRON_FLUX_SECONDARY_3DAY = [
    {"time_tag": "2026-12-23T09:15:00Z", "satellite": 18,
     "flux": 4.0, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-26T09:10:00Z", "satellite": 18,
     "flux": 1234.5, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-26T09:11:00Z", "satellite": "18",
     "flux": None, "energy": ">=2 MeV"},
    "malformed",
]
DIFFERENTIAL_ELECTRON_SECONDARY_3DAY = [
    {"time_tag": "2026-12-23T09:15:00Z", "satellite": 18,
     "flux": 776.5, "energy": "129 keV"},
    {"time_tag": "2026-12-26T09:10:00Z", "satellite": 18,
     "flux": 2500.5, "energy": "865 keV"},
    {"time_tag": "2026-12-26T09:11:00Z", "satellite": "18",
     "flux": None, "energy": "129 keV"},
    "malformed",
]
XRAY_FLARES_7DAY_SECONDARY = [
    {"time_tag": "2026-12-21T17:11:00Z",
     "begin_time": "2026-12-21T17:11:00Z",
     "begin_class": "B1.5",
     "max_time": "2026-12-21T17:21:00Z",
     "max_class": "B2.4", "max_xrlong": 2.4e-07,
     "max_ratio": None, "max_ratio_time": None,
     "current_int_xrlong": 0.000308,
     "end_time": "2026-12-21T17:35:00Z",
     "end_class": "B2.0", "satellite": 19},
    {"time_tag": "2026-12-25T21:27:00Z",
     "begin_time": "2026-12-25T21:27:00Z",
     "begin_class": "B4.4",
     "max_time": "2026-12-25T21:39:00Z",
     "max_class": "C1.0", "max_xrlong": 1.0e-06,
     "max_ratio": 0.468,
     "end_time": "2026-12-25T21:45:00Z",
     "end_class": "B5.8", "satellite": "19"},
    "malformed",
]

SENTRY_IMPACTS = {"count": "3", "data": [
    {"des": "2011 TO", "fullname": "(2011 TO)",
     "id": "bK11T00O", "diameter": "0.018", "h": "26.32",
     "ip": "2.952e-06", "ps_cum": "-6.15", "ps_max": "-6.15",
     "ts_max": "0", "v_inf": "8.55", "n_imp": 1,
     "range": "2064-2064", "last_obs": "2013-01-12"},
    {"des": "2026 XM12", "fullname": "(2026 XM12)",
     "id": "bK26X12M", "diameter": "0.01", "h": "27.60",
     "ip": "0.000271777564", "ps_cum": "-5.17",
     "ps_max": "-5.53", "ts_max": "0",
     "v_inf": "3.99313734024785", "n_imp": 85,
     "range": "2065-2126", "last_obs": "2026-12-21"},
    {"des": "2099 ZZ", "fullname": None, "id": None,
     "diameter": None, "h": None, "ip": None,
     "ps_cum": None, "ps_max": None, "ts_max": None,
     "v_inf": None, "n_imp": "many", "range": None,
     "last_obs": None},
    "malformed",
]}
SCOUT_NEOCP = {"count": "2", "data": [
    {"objectName": "A11LmaH", "neoScore": 100,
     "phaScore": 0, "rating": 1, "nObs": 4, "H": "27.3",
     "Vmag": "27.3", "caDist": "0.12", "moid": "0.0003",
     "arc": "0.60", "elong": "35", "rate": "0.4",
     "vInf": "12.8", "ra": "19:22", "dec": "-57",
     "lastRun": "2026-12-21 18:25",
     "tEphem": "2026-12-26 09:30"},
    {"objectName": "v21dec6", "neoScore": 100,
     "phaScore": 23, "rating": None, "nObs": 2,
     "H": "19.0", "Vmag": "20.7", "caDist": None,
     "moid": "0.2", "arc": "0.05", "elong": "46",
     "rate": "2.3", "vInf": None, "ra": "21:41",
     "dec": "-24", "lastRun": "2026-12-21 19:26",
     "tEphem": "2026-12-26 09:30"},
    "malformed",
]}
SUNSPOT_REPORT = [
    {"time_tag": "2026-12-26T07:13:00",
     "Observatory": "SVI", "Region": 4597, "Latitude": -9,
     "Longitude": 38, "Location": "S09E38", "Area": 40,
     "Numspot": 1, "Spotclass": "Hax", "Magclass": "A",
     "Quality": 2, "Type": "spt"},
    {"time_tag": "2026-11-26T16:35:00",
     "Observatory": "HOL", "Region": 4581, "Latitude": -7,
     "Longitude": -62, "Location": "S07W62", "Area": 0,
     "Numspot": 1, "Spotclass": "Axx", "Magclass": "A",
     "Quality": 3, "Type": "spt"},
    {"time_tag": "2026-12-25T00:00:00",
     "Observatory": None, "Region": None, "Latitude": None,
     "Longitude": None, "Location": None, "Area": None,
     "Numspot": None, "Spotclass": None, "Magclass": None,
     "Quality": None, "Type": None},
    "malformed",
]

XRAY_FLUX_6HOUR = [
    {"time_tag": "2026-12-26T03:40:00Z", "satellite": 18,
     "flux": 1.8e-08, "observed_flux": 1.1e-07,
     "electron_correction": 9.4e-08,
     "electron_contaminaton": True, "energy": "0.05-0.4nm"},
    {"time_tag": "2026-12-26T03:41:00Z", "satellite": 18,
     "flux": 2.5e-07, "observed_flux": 3.0e-07,
     "electron_correction": 5.0e-08,
     "electron_contaminaton": False, "energy": "0.1-0.8nm"},
    {"time_tag": "2026-12-26T03:42:00Z", "satellite": "x",
     "flux": None, "observed_flux": None,
     "electron_correction": None,
     "electron_contaminaton": None, "energy": None},
    "malformed",
]
PROTON_FLUX_6HOUR = [
    {"time_tag": "2026-12-26T03:40:00Z", "satellite": 18,
     "flux": 2.1, "energy": ">=1 MeV"},
    {"time_tag": "2026-12-26T03:41:00Z", "satellite": 18,
     "flux": 12.5, "energy": ">=10 MeV"},
    {"time_tag": "2026-12-26T03:42:00Z", "satellite": None,
     "flux": None, "energy": None},
    "malformed",
]
MAGNETOMETER_6HOUR = [
    {"time_tag": "2026-12-26T03:40:00Z", "satellite": 19,
     "He": 36.4, "Hp": 74.9, "Hn": 1.0, "total": 83.3,
     "arcjet_flag": False},
    {"time_tag": "2026-12-26T03:41:00Z", "satellite": 19,
     "He": None, "Hp": None, "Hn": None, "total": 90.0,
     "arcjet_flag": True},
    {"time_tag": "2026-12-26T03:42:00Z", "satellite": "x",
     "He": None, "Hp": None, "Hn": None, "total": None,
     "arcjet_flag": "yes"},
    "malformed",
]

ELECTRON_FLUX_6HOUR = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 19,
     "flux": 1777.6, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-26T04:05:00Z", "satellite": 19,
     "flux": 850.0, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-26T04:10:00Z", "satellite": "x",
     "flux": None, "energy": None},
    "malformed",
]
DIFFERENTIAL_ELECTRON_6HOUR = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 19,
     "flux": 15234.2, "energy": "134 keV"},
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 19,
     "flux": 900.0, "energy": "275 keV"},
    {"time_tag": "2026-12-26T04:01:00Z", "satellite": None,
     "flux": None, "energy": None},
    "malformed",
]
DIFFERENTIAL_PROTON_6HOUR = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 18,
     "flux": 0.0024, "energy": "1020-1860 keV",
     "yaw_flip": 0, "channel": "P1"},
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 18,
     "flux": 0.0011, "energy": "1900-2300 keV",
     "yaw_flip": 1, "channel": "P2"},
    {"time_tag": "2026-12-26T04:01:00Z", "satellite": "x",
     "flux": None, "energy": None, "yaw_flip": "yes",
     "channel": None},
    "malformed",
]

ELECTRON_FLUX_SECONDARY_6HOUR = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 18,
     "flux": 2466.5, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-26T04:05:00Z", "satellite": 18,
     "flux": 850.0, "energy": ">=2 MeV"},
    {"time_tag": "2026-12-26T04:10:00Z", "satellite": "x",
     "flux": None, "energy": None},
    "malformed",
]
PROTON_FLUX_SECONDARY_6HOUR = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 19,
     "flux": 12.5, "energy": ">=10 MeV"},
    {"time_tag": "2026-12-26T04:05:00Z", "satellite": 19,
     "flux": 1.1447, "energy": ">=1 MeV"},
    {"time_tag": "2026-12-26T04:10:00Z", "satellite": None,
     "flux": None, "energy": None},
    "malformed",
]
MAGNETOMETER_SECONDARY_6HOUR = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 18,
     "He": 9.9222, "Hp": 87.0119, "Hn": 18.3194,
     "total": 89.4714, "arcjet_flag": False},
    {"time_tag": "2026-12-26T04:01:00Z", "satellite": 18,
     "He": 10.0, "Hp": 80.0, "Hn": 20.0,
     "total": 100.0, "arcjet_flag": True},
    {"time_tag": "2026-12-26T04:02:00Z", "satellite": "x",
     "He": None, "Hp": None, "Hn": None,
     "total": None, "arcjet_flag": "yes"},
    "malformed",
]

DIFF_ELECTRON_SECONDARY_6HOUR = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 18,
     "flux": 18728.955, "energy": "129 keV"},
    {"time_tag": "2026-12-26T04:05:00Z", "satellite": 18,
     "flux": 46.968, "energy": "1514 keV"},
    {"time_tag": "2026-12-26T04:10:00Z", "satellite": "x",
     "flux": None, "energy": None},
    "malformed",
]
DIFF_PROTON_SECONDARY_6HOUR = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 19,
     "flux": 0.000893, "energy": "1020-1860 keV",
     "yaw_flip": 0, "channel": "P1"},
    {"time_tag": "2026-12-26T04:05:00Z", "satellite": 19,
     "flux": 6.967e-07, "energy": "115000-143000 keV",
     "yaw_flip": 1, "channel": "P8C"},
    {"time_tag": "2026-12-26T04:10:00Z", "satellite": None,
     "flux": None, "energy": None, "yaw_flip": "x",
     "channel": None},
    "malformed",
]
XRAY_SECONDARY_6HOUR = [
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 19,
     "flux": 1.0e-09, "observed_flux": 4.988e-08,
     "electron_correction": 7.006e-08,
     "energy": "0.05-0.4nm"},
    {"time_tag": "2026-12-26T04:01:00Z", "satellite": 19,
     "flux": 4.174e-07, "observed_flux": 5.032e-07,
     "electron_correction": 8.580e-08,
     "energy": "0.1-0.8nm"},
    {"time_tag": "2026-12-26T04:02:00Z", "satellite": "x",
     "flux": None, "observed_flux": None,
     "electron_correction": None, "energy": None},
    "malformed",
]

RTSW_EPHEMERIDES = [
    {"time_tag": "2026-12-26T11:00:00", "active": False,
     "source": "ACE", "cadence": 3600, "x_gci": 161772,
     "y_gci": -1415913, "z_gci": -591029, "vx_gci": None,
     "vy_gci": None, "vz_gci": None, "x_gse": 1543476,
     "y_gse": 44646, "z_gse": 19134, "vx_gse": -1.5,
     "vy_gse": 2.5, "vz_gse": None},
    {"time_tag": "2026-12-26T12:00:00", "active": True,
     "source": "DSCOVR", "cadence": "x", "x_gci": None,
     "y_gci": None, "z_gci": None, "vx_gci": None,
     "vy_gci": None, "vz_gci": None, "x_gse": 1500000,
     "y_gse": None, "z_gse": None, "vx_gse": None,
     "vy_gse": None, "vz_gse": None},
    "malformed",
]
TRACKED_SATELLITES = [
    {"name": "iss", "id": 25544},
    {"name": "unknown", "id": None},
    "malformed",
]
COORDINATES_LOOKUP = {
    "latitude": "6.45", "longitude": "3.39",
    "timezone_id": "Africa/Lagos", "offset": 1,
    "country_code": "NG",
    "map_url": "https://maps.google.com/maps?q=6.45,3.39&z=4"}

SATELLITE_CATALOG_ENTRY = [
    {"OBJECT_NAME": "ISS (ZARYA)",
     "OBJECT_ID": "1998-067A", "NORAD_CAT_ID": 25544,
     "OBJECT_TYPE": "PAY", "OPS_STATUS_CODE": "+",
     "OWNER": "ISS", "LAUNCH_DATE": "1998-11-20",
     "LAUNCH_SITE": "TYMSC", "DECAY_DATE": "",
     "PERIOD": 92.9, "INCLINATION": 51.63,
     "APOGEE": 421, "PERIGEE": 412, "RCS": 399.0524,
     "ORBIT_CENTER": "EA", "ORBIT_TYPE": "ORB"},
    "malformed",
]
SOLAR_EDITED_EVENTS = [
    {"begin_datetime": "2026-12-26T08:37:00",
     "max_datetime": "2026-12-26T08:45:00",
     "end_datetime": "2026-12-26T08:51:00",
     "observatory": "G18", "quality": "5",
     "type": "XRA", "coded_type": 1, "location": "",
     "frequency": "1-8A", "particulars1": "C1.2",
     "particulars2": "9.6E-04", "particulars3": None},
    {"begin_datetime": "2026-12-26T09:00:00",
     "max_datetime": None, "end_datetime": None,
     "observatory": None, "quality": None,
     "type": "XRA", "coded_type": "x",
     "location": None, "frequency": None,
     "particulars1": None, "particulars2": None,
     "particulars3": None},
    "malformed",
]
SMALL_BODY_QUERY = {
    "signature": {"source": "NASA/JPL SBDB Query API",
                  "version": "1.0"},
    "fields": ["full_name", "pdes", "class"],
    "data": [["     1 Ceres (A801 AA)", "1", "MBA"],
             ["     2 Pallas (A802 FA)", "2", "MBA"],
             ["bad"]],
    "count": 1608244}

SATELLITE_POSITIONS = [
    {"name": "iss", "id": 25544, "latitude": 4.31,
     "longitude": 164.96, "altitude": 421.34,
     "velocity": 27567.49, "visibility": "eclipsed",
     "footprint": 4514.28, "timestamp": 1798284434,
     "solar_lat": -23.35, "solar_lon": 8.32,
     "units": "kilometers"},
    {"name": "iss", "id": 25544, "latitude": -42.05,
     "longitude": 11.55, "altitude": 428.86,
     "velocity": 27557.85, "visibility": "",
     "footprint": 4552.29, "timestamp": 1798288034,
     "solar_lat": -23.35, "solar_lon": 353.33,
     "units": "kilometers"},
    "malformed",
]
SATELLITE_CATALOG_GROUP = [
    {"OBJECT_NAME": "ISS (ZARYA)",
     "OBJECT_ID": "1998-067A", "NORAD_CAT_ID": 25544,
     "OBJECT_TYPE": "PAY", "OPS_STATUS_CODE": "+",
     "OWNER": "ISS", "LAUNCH_DATE": "1998-11-20",
     "DECAY_DATE": ""},
    {"OBJECT_NAME": "OLD STATION",
     "OBJECT_ID": "2000-001A", "NORAD_CAT_ID": 26000,
     "OBJECT_TYPE": "PAY", "OPS_STATUS_CODE": "-",
     "OWNER": "ISS", "LAUNCH_DATE": "2000-01-01",
     "DECAY_DATE": "2020-01-01"},
    "malformed",
]
STELLAR_HOSTS = [
    {"hostname": "HD 115404 A", "sy_snum": 1,
     "sy_pnum": 2, "st_teff": None, "st_rad": None,
     "st_mass": None, "sy_dist": 10.9816},
    {"hostname": "GJ 508.2", "sy_snum": 1,
     "sy_pnum": 1, "st_teff": 3720.0, "st_rad": 0.53,
     "st_mass": 0.54, "sy_dist": 16.6374},
    "malformed",
]

XRAY_FLUX_1DAY = [
    {"time_tag": "2026-12-25T05:00:00Z", "satellite": 18,
     "flux": 2.0e-6, "observed_flux": 2.1e-6,
     "electron_correction": 1.0e-7,
     "energy": "0.1-0.8nm"},
    {"time_tag": "2026-12-26T04:00:00Z", "satellite": 18,
     "flux": 3.2e-6, "observed_flux": 3.3e-6,
     "electron_correction": None,
     "energy": "0.1-0.8nm"},
    {"time_tag": "2026-12-26T05:00:00Z", "satellite": 18,
     "flux": 1.5e-5, "observed_flux": None,
     "electron_correction": 2.0e-7,
     "energy": "0.1-0.8nm"},
    {"time_tag": "2026-12-26T05:30:00Z", "satellite": 18,
     "flux": 8.0e-8, "observed_flux": 8.0e-8,
     "electron_correction": 1.0e-8,
     "energy": "0.05-0.4nm"},
    {"time_tag": "bad", "satellite": 18, "flux": None,
     "energy": "0.1-0.8nm"},
    "malformed",
]
NEAREST_PLANETS = [
    {"pl_name": "Barnard c", "hostname": "Barnard's star",
     "pl_orbper": 6.739, "pl_rade": None,
     "pl_bmasse": 0.37, "sy_dist": 1.82655,
     "disc_year": 2024},
    {"pl_name": "Proxima Cen b", "hostname": "Proxima Cen",
     "pl_orbper": 11.186, "pl_rade": None,
     "pl_bmasse": 1.07, "sy_dist": 1.30119,
     "disc_year": 2016},
    "malformed",
]
SMALL_BODY_CLASS = {
    "signature": {"source": "NASA/JPL SBDB Query API",
                  "version": "1.0"},
    "fields": ["full_name", "pdes", "class", "diameter"],
    "data": [["  1566 Icarus (1949 MA)", "1566", "APO",
              "1.0"],
             ["  1620 Geographos (1951 RA)", "1620",
              "APO", ""],
             ["bad"]],
    "count": 24811}

TEMPERATE_PLANETS = [
    {"pl_name": "GJ 1002 c", "hostname": "GJ 1002",
     "pl_orbper": 21.202, "pl_rade": 1.03,
     "pl_eqt": 201.1, "sy_dist": 4.84867,
     "disc_year": 2022},
    {"pl_name": "GJ 1002 b", "hostname": "GJ 1002",
     "pl_orbper": 10.3465, "pl_rade": None,
     "pl_eqt": 230.9, "sy_dist": 4.84867,
     "disc_year": 2022},
    {"pl_name": "Proxima Cen b", "hostname": "Proxima Cen",
     "pl_orbper": 11.186, "pl_rade": 1.03,
     "pl_eqt": 234.0, "sy_dist": 1.30119,
     "disc_year": 2016},
    "malformed",
]
MULTIPLANET_SYSTEMS = [
    {"hostname": "55 Cnc", "sy_pnum": 7,
     "sy_dist": 12.5855},
    {"hostname": "TRAPPIST-1", "sy_pnum": 7,
     "sy_dist": 12.43},
    {"hostname": "HD 10180", "sy_pnum": 9,
     "sy_dist": None},
    "malformed",
]
SMALL_BODY_GROUP = {
    "signature": {"source": "NASA/JPL SBDB Query API",
                  "version": "1.0"},
    "fields": ["full_name", "pdes", "class", "diameter"],
    "data": [["  1566 Icarus (1949 MA)", "1566", "APO",
              "1.0"],
             ["  1620 Geographos (1951 RA)", "1620",
              "APO", ""],
             ["bad"]],
    "count": 2557}

HOT_JUPITERS = [
    {"pl_name": "TOI-1268 b", "hostname": "TOI-1268",
     "pl_orbper": 8.1577094, "pl_rade": 9.1,
     "pl_bmasse": 96.4, "sy_dist": 109.557,
     "disc_year": 2022},
    {"pl_name": "HD 63454 b", "hostname": "HD 63454",
     "pl_orbper": 2.81805, "pl_rade": 12.31,
     "pl_bmasse": None, "sy_dist": 37.6894,
     "disc_year": 2005},
    {"pl_name": "WASP-12b", "hostname": "WASP-12",
     "pl_orbper": 1.09142, "pl_rade": 18.0,
     "pl_bmasse": 448.0, "sy_dist": 427.0,
     "disc_year": 2009},
    "malformed",
]
BINARY_STAR_HOSTS = [
    {"hostname": "NGTS-3 A", "sy_snum": 2,
     "sy_pnum": 1, "sy_dist": 743.972},
    {"hostname": "Kepler-444", "sy_snum": 3,
     "sy_pnum": 5, "sy_dist": 36.4396},
    {"hostname": "Alpha Cen A", "sy_snum": 2,
     "sy_pnum": 1, "sy_dist": None},
    "malformed",
]
SMALL_BODY_KIND = {
    "signature": {"source": "NASA/JPL SBDB Query API",
                  "version": "1.0"},
    "fields": ["full_name", "pdes", "class", "diameter"],
    "data": [["     1P/Halley", "1P", "HTC", "11.0"],
             ["     2P/Encke", "2P", "ETc", None],
             ["bad"]],
    "count": 4099}



ECCENTRIC_PLANETS = [
    {"pl_name": "HD 7449 b", "hostname": "HD 7449",
     "pl_orbper": 1270.55195, "pl_orbeccen": 0.752,
     "pl_rade": 12.6, "sy_dist": 38.662,
     "disc_year": 2011},
    {"pl_name": "TOI-969 c", "hostname": "TOI-969",
     "pl_orbper": 1700.0, "pl_orbeccen": 0.628,
     "pl_rade": None, "sy_dist": 77.2554,
     "disc_year": 2022},
    {"pl_name": "HD 80606 b", "hostname": "HD 80606",
     "pl_orbper": 111.4367, "pl_orbeccen": 0.933,
     "pl_rade": 10.2, "sy_dist": 66.0,
     "disc_year": 2001},
    "malformed",
]
SUPER_EARTH_PLANETS = [
    {"pl_name": "Kepler-1711 b", "hostname": "Kepler-1711",
     "pl_orbper": 21.06080055, "pl_rade": 1.923,
     "pl_bmasse": 4.36, "sy_dist": 590.268,
     "disc_year": 2021},
    {"pl_name": "TOI-201 d", "hostname": "TOI-201",
     "pl_orbper": 5.84889, "pl_rade": 1.39,
     "pl_bmasse": None, "sy_dist": 113.825,
     "disc_year": 2026},
    {"pl_name": "GJ 357 b", "hostname": "GJ 357",
     "pl_orbper": 3.9306, "pl_rade": 1.22,
     "pl_bmasse": 1.84, "sy_dist": 9.44,
     "disc_year": 2019},
    "malformed",
]
IMAGED_PLANETS = [
    {"pl_name": "HD 143811 AB b",
     "hostname": "HD 143811 A",
     "discoverymethod": "Imaging",
     "pl_orbper": 117000.0, "sy_dist": 136.608,
     "disc_year": 2025},
    {"pl_name": "USco1556 b", "hostname": "USco1556 A",
     "discoverymethod": "Imaging",
     "pl_orbper": None, "sy_dist": 140.635,
     "disc_year": 2019},
    {"pl_name": "Beta Pic b", "hostname": "Beta Pic",
     "discoverymethod": "Imaging",
     "pl_orbper": 8000.0, "sy_dist": 19.44,
     "disc_year": 2008},
    "malformed",
]

MICROLENSING_PLANETS = [
    {"pl_name": "OGLE-2016-BLG-1266L b",
     "hostname": "OGLE-2016-BLG-1266L",
     "discoverymethod": "Microlensing",
     "pl_orbper": None, "sy_dist": 3080.0,
     "disc_year": 2018},
    {"pl_name": "TCP J05074264+2447555 b",
     "hostname": "TCP J05074264+2447555",
     "discoverymethod": "Microlensing",
     "pl_orbper": None, "sy_dist": 400.0,
     "disc_year": 2019},
    {"pl_name": "OGLE-2017-BLG-1434L b",
     "hostname": "OGLE-2017-BLG-1434L",
     "discoverymethod": "Microlensing",
     "pl_orbper": None, "sy_dist": 860.0,
     "disc_year": 2018},
    "malformed",
]
PULSAR_TIMING_PLANETS = [
    {"pl_name": "PSR B0329+54 b",
     "hostname": "PSR B0329+54",
     "discoverymethod": "Pulsar Timing",
     "pl_orbper": 10140.0, "sy_dist": 504.93312058,
     "disc_year": 2017},
    {"pl_name": "PSR J2322-2650 b",
     "hostname": "PSR J2322-2650",
     "discoverymethod": "Pulsar Timing",
     "pl_orbper": 0.322964, "sy_dist": 230.0,
     "disc_year": 2011},
    {"pl_name": "PSR B1257+12 d",
     "hostname": "PSR B1257+12",
     "discoverymethod": "Pulsar Timing",
     "pl_orbper": 98.2114, "sy_dist": 600.0,
     "disc_year": 1992},
    "malformed",
]
ASTROMETRY_PLANETS = [
    {"pl_name": "HD 120056 b", "hostname": "HD 120056",
     "discoverymethod": "Astrometry",
     "pl_orbper": 324.5, "sy_dist": 95.5659,
     "disc_year": 2026},
    {"pl_name": "GJ 896 A b", "hostname": "GJ 896 A",
     "discoverymethod": "Astrometry",
     "pl_orbper": 284.39, "sy_dist": 6.25,
     "disc_year": 2022},
    {"pl_name": "Gaia-5 b", "hostname": "Gaia-5",
     "discoverymethod": "Astrometry",
     "pl_orbper": None, "sy_dist": 41.1813,
     "disc_year": 2025},
    "malformed",
]
TRANSIT_TIMING_PLANETS = [
    {"pl_name": "TOI-1266 d", "hostname": "TOI-1266",
     "discoverymethod": "Transit Timing Variations",
     "pl_orbper": 32.509, "sy_dist": 36.0118,
     "disc_year": 2025},
    {"pl_name": "AU Mic d", "hostname": "AU Mic",
     "discoverymethod": "Transit Timing Variations",
     "pl_orbper": 12.73596, "sy_dist": 9.7221,
     "disc_year": 2023},
    {"pl_name": "Kepler-138 e", "hostname": "Kepler-138",
     "discoverymethod": "Transit Timing Variations",
     "pl_orbper": None, "sy_dist": 66.8624,
     "disc_year": 2022},
    "malformed",
]
ECLIPSE_TIMING_PLANETS = [
    {"pl_name": "DE CVn b", "hostname": "DE CVn",
     "discoverymethod": "Eclipse Timing Variations",
     "pl_orbper": 4098.1, "sy_dist": 30.5225,
     "disc_year": 2018},
    {"pl_name": "RR Cae b", "hostname": "RR Cae",
     "discoverymethod": "Eclipse Timing Variations",
     "pl_orbper": 4343.5, "sy_dist": 21.1916,
     "disc_year": 2012},
    {"pl_name": "HU Aqr AB b", "hostname": "HU Aqr",
     "discoverymethod": "Eclipse Timing Variations",
     "pl_orbper": None, "sy_dist": 192.19807871,
     "disc_year": 2011},
    "malformed",
]
ORBITAL_BRIGHTNESS_PLANETS = [
    {"pl_name": "KIC 8121913 b",
     "hostname": "KIC 8121913",
     "discoverymethod": "Orbital Brightness Modulation",
     "pl_orbper": 3.294601, "sy_dist": 707.303,
     "disc_year": 2021},
    {"pl_name": "KIC 5479689 b",
     "hostname": "KIC 5479689",
     "discoverymethod": "Orbital Brightness Modulation",
     "pl_orbper": 1.701531, "sy_dist": 454.95,
     "disc_year": 2021},
    {"pl_name": "Kepler-76 b", "hostname": "Kepler-76",
     "discoverymethod": "Orbital Brightness Modulation",
     "pl_orbper": None, "sy_dist": 822.96,
     "disc_year": 2013},
    "malformed",
]


def fetch(url):
    if "Transit+Timing+Variations" in url:
        return TRANSIT_TIMING_PLANETS
    if "Eclipse+Timing+Variations" in url:
        return ECLIPSE_TIMING_PLANETS
    if "Orbital+Brightness+Modulation" in url:
        return ORBITAL_BRIGHTNESS_PLANETS
    if "discoverymethod" in url and "Microlensing" in url:
        return MICROLENSING_PLANETS
    if "discoverymethod" in url and "Pulsar" in url:
        return PULSAR_TIMING_PLANETS
    if "discoverymethod" in url and "Astrometry" in url:
        return ASTROMETRY_PLANETS
    if "pl_orbeccen" in url:
        return ECCENTRIC_PLANETS
    if "between+1.25" in url:
        return SUPER_EARTH_PLANETS
    if "discoverymethod" in url and "Imaging" in url:
        return IMAGED_PLANETS
    if "pl_orbper+%3C" in url:
        return HOT_JUPITERS
    if "sy_snum+%3E" in url:
        return BINARY_STAR_HOSTS
    if "sbdb_query.api" in url and "sb-kind" in url:
        return SMALL_BODY_KIND
    if "pl_eqt" in url:
        return TEMPERATE_PLANETS
    if "sy_pnum" in url and "%3E" in url:
        return MULTIPLANET_SYSTEMS
    if "sbdb_query.api" in url and "sb-group" in url:
        return SMALL_BODY_GROUP
    if "primary/xrays-1-day" in url:
        return XRAY_FLUX_1DAY
    if "sy_dist" in url and "%3C" in url:
        return NEAREST_PLANETS
    if "sbdb_query.api" in url and "sb-class" in url:
        return SMALL_BODY_CLASS
    if "/positions?" in url:
        return SATELLITE_POSITIONS
    if "satcat/records.php" in url and "GROUP=" in url:
        return SATELLITE_CATALOG_GROUP
    if "stellarhosts" in url:
        return STELLAR_HOSTS
    if "satcat/records.php" in url:
        return SATELLITE_CATALOG_ENTRY
    if "edited_events.json" in url:
        return SOLAR_EDITED_EVENTS
    if "sbdb_query.api" in url:
        return SMALL_BODY_QUERY
    if "rtsw_ephemerides_1h" in url:
        return RTSW_EPHEMERIDES
    if url.endswith("/v1/satellites"):
        return TRACKED_SATELLITES
    if "/v1/coordinates/" in url:
        return COORDINATES_LOOKUP
    if "secondary/differential-electrons-6-hour" in url:
        return DIFF_ELECTRON_SECONDARY_6HOUR
    if "secondary/differential-protons-6-hour" in url:
        return DIFF_PROTON_SECONDARY_6HOUR
    if "secondary/xrays-6-hour" in url:
        return XRAY_SECONDARY_6HOUR
    if "secondary/integral-electrons-6-hour" in url:
        return ELECTRON_FLUX_SECONDARY_6HOUR
    if "secondary/integral-protons-6-hour" in url:
        return PROTON_FLUX_SECONDARY_6HOUR
    if "secondary/magnetometers-6-hour" in url:
        return MAGNETOMETER_SECONDARY_6HOUR
    if "primary/integral-electrons-6-hour" in url:
        return ELECTRON_FLUX_6HOUR
    if "primary/differential-electrons-6-hour" in url:
        return DIFFERENTIAL_ELECTRON_6HOUR
    if "primary/differential-protons-6-hour" in url:
        return DIFFERENTIAL_PROTON_6HOUR
    if "primary/xrays-6-hour" in url:
        return XRAY_FLUX_6HOUR
    if "primary/integral-protons-6-hour" in url:
        return PROTON_FLUX_6HOUR
    if "primary/magnetometers-6-hour" in url:
        return MAGNETOMETER_6HOUR
    if "secondary/integral-electrons-3-day" in url:
        return ELECTRON_FLUX_SECONDARY_3DAY
    if "secondary/differential-electrons-3-day" in url:
        return DIFFERENTIAL_ELECTRON_SECONDARY_3DAY
    if "secondary/xray-flares-7-day" in url:
        return XRAY_FLARES_7DAY_SECONDARY
    if "ssd-api.jpl.nasa.gov/sentry.api" in url:
        return SENTRY_IMPACTS
    if "ssd-api.jpl.nasa.gov/scout.api" in url:
        return SCOUT_NEOCP
    if "services.swpc.noaa.gov/json/sunspot_report" in url:
        return SUNSPOT_REPORT
    if "celestrak.org" in url and "GROUP=" in url:
        return SAT_GROUP
    if "secondary/magnetometers-3-day" in url:
        return MAGNETOMETER_SECONDARY_3DAY
    if "secondary/integral-protons-3-day" in url:
        return PROTON_FLUX_SECONDARY_3DAY
    if "secondary/differential-electrons-1-day" in url:
        return DIFFERENTIAL_ELECTRON_SECONDARY
    if "primary/differential-electrons-3-day" in url:
        return DIFFERENTIAL_ELECTRON_3DAY
    if "primary/magnetometers-3-day" in url:
        return MAGNETOMETER_3DAY
    if "secondary/differential-protons-1-day" in url:
        return DIFFERENTIAL_PROTON_SECONDARY
    if "secondary/integral-protons-1-day" in url:
        return PROTON_FLUX_SECONDARY
    if "secondary/magnetometers-1-day" in url:
        return MAGNETOMETER_SECONDARY
    if "secondary/xrays-1-day" in url:
        return XRAY_FLUX_SECONDARY
    if "integral-protons-3-day" in url:
        return PROTON_FLUX_3DAY
    if "boulder_k_index_1m" in url:
        return BOULDER_K_MINUTE
    if "secondary/integral-electrons-1-day" in url:
        return ELECTRON_FLUX_SECONDARY
    if "secondary/xray-flares-latest" in url:
        return XRAY_FLARE_LATEST_SECONDARY
    if "integral-electrons-3-day" in url:
        return ELECTRON_FLUX_3DAY
    if "10cm-flux" in url:
        return SOLAR_FLUX_10CM
    if "ovation_aurora_latest" in url:
        return AURORA_OVATION
    if "xray-flares-7-day" in url:
        return XRAY_FLARES_7DAY
    if "solar_probabilities" in url:
        return SOLAR_PROBABILITIES
    if "xray-flares-latest" in url:
        return XRAY_FLARE_LATEST
    if "observed-solar-cycle-indices" in url:
        return SOLAR_CYCLE_OBSERVED
    if "predicted-solar-cycle" in url:
        return SOLAR_CYCLE_PREDICTED
    if "differential-protons-1-day" in url:
        return DIFF_PROTONS
    if "differential-electrons-1-day" in url:
        return DIFF_ELECTRONS
    if "planetary_k_index_1m" in url:
        return KP_MINUTE
    if "magnetometers-1-day" in url:
        return MAGNETOMETER
    if "f107_cm_flux" in url:
        return RADIO_FLUX
    if "noaa-scales" in url:
        return NOAA_SCALES
    if "integral-electrons-1-day" in url:
        return ELECTRONS
    if "kyoto-dst" in url:
        return DST
    if "fireball.api" in url:
        return FIREBALLS
    if "integral-protons-1-day" in url:
        return PROTONS
    if "solar_regions.json" in url:
        return SOLAR_REGIONS
    if "celestrak.org" in url and "NAME=" in url:
        return SAT_SEARCH
    if "xrays-1-day" in url:
        return FLARES
    if "celestrak.org" in url:
        if "CATNR=20580" in url:
            return HST_ELEMENTS
        if "CATNR=48274" in url:
            return TIANGONG_ELEMENTS
        if "CATNR=41866" in url:
            return GEO_ELEMENTS
        if "CATNR=999999" in url:
            return []
        return ELEMENTS
    if "ll.thespacedevs.com" in url and "/astronaut/" in url:
        return PEOPLE
    if "ll.thespacedevs.com" in url and "/spacestation/" in url:
        return STATIONS
    if "ll.thespacedevs.com" in url and "upcoming" in url \
            and "mode=detailed" in url:
        return LAUNCH_WINDOWS
    if "ll.thespacedevs.com" in url and "/launch/" in url \
            and "upcoming" not in url:
        return LAUNCH_DETAIL
    if "wheretheiss" in url:
        return ISS_FIX
    if "ll.thespacedevs.com" in url:
        return LAUNCHES
    if "sbdb.api" in url and "sstr=99942" in url:
        return SBDB_APOPHIS
    if "sbdb.api" in url:
        return SBDB_AMBIGUOUS
    if "propagated-solar-wind" in url:
        return SOLAR_WIND
    if "ssd-api.jpl.nasa.gov" in url and "des=99942" in url:
        return CLOSE_DETAIL
    if "ssd-api.jpl.nasa.gov" in url and "kind=c" in url:
        return COMETS
    if "ssd-api.jpl.nasa.gov" in url:
        return NEO
    if "noaa-planetary-k-index-forecast" in url:
        return KP_FORECAST
    if "noaa-planetary-k-index" in url:
        return KP
    if "solar-wind-speed" in url:
        return WIND
    if "solar-wind-mag-field" in url:
        return MAG
    if "alerts.json" in url:
        return ALERTS
    if "exoplanetarchive" in url:
        return EXOPLANETS
    raise AssertionError(url)


def call(*args, **kwargs):
    kwargs.setdefault("_fetch", fetch)
    kwargs.setdefault("_now", lambda: NOW)
    return space_observatory(*args, **kwargs)


class SpaceObservatoryTests(unittest.TestCase):
    def test_status_no_network(self):
        out = space_observatory("status", _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertIn("iss", out["actions"])
        self.assertEqual(out["provenance"]["evidence"],
                         "local_computed")
        self.assertEqual(out["provenance"]["network"],
                         "none claimed")

    def test_sources_keyless_allowlist(self):
        out = call("sources")
        self.assertTrue(out["ok"])
        self.assertIn("celestrak.org", out["allowed_hosts"])
        self.assertIn("none", out["keys_required"])

    def test_kepler_solver(self):
        self.assertAlmostEqual(
            kepler_eccentric_anomaly(1.0, 0.0), 1.0, places=12)
        for ecc in (0.0006647, 0.3, 0.7):
            e_anom = kepler_eccentric_anomaly(2.0, ecc)
            self.assertAlmostEqual(
                e_anom - ecc * math.sin(e_anom), 2.0, places=10)

    def test_propagate_iss_physical_ranges(self):
        when = datetime(2026, 12, 26, 6, 0, tzinfo=timezone.utc)
        out = propagate_iss(ELEMENTS[0], when)
        self.assertTrue(-52 < out["latitude"] < 52)
        self.assertTrue(-180 <= out["longitude"] <= 180)
        self.assertTrue(350 < out["altitude_km"] < 500)
        self.assertTrue(7.4 < out["velocity_km_s"] < 7.9)
        self.assertTrue(90 < out["period_minutes"] < 95)

    def test_iss_position_and_provenance(self):
        out = call("iss")
        self.assertTrue(out["ok"])
        self.assertEqual(out["mode"], "elements_propagated")
        self.assertTrue(12 < out["elements_age_hours"] < 14)
        self.assertIn("secular J2", out["model_note"])
        self.assertIn("not SGP4", out["model_note"])
        prov = out["provenance"]
        self.assertEqual(prov["evidence"], "injected_fixture")
        self.assertIn("celestrak", prov["rung"])
        self.assertEqual(prov["retrieved_at"], NOW)
        self.assertIsNone(out["passes"])

    def test_iss_passes_for_observer(self):
        out = call("iss", latitude=6.45, longitude=3.39, hours=72,
                   min_elevation=10)
        self.assertTrue(out["ok"])
        self.assertIn("elevation_deg", out["observer"])
        self.assertGreaterEqual(len(out["passes"]), 1)
        for row in out["passes"]:
            self.assertGreaterEqual(row["max_elevation_deg"], 10)
            self.assertLessEqual(row["rise_utc"], row["peak_utc"])
            self.assertLessEqual(row["peak_utc"], row["set_utc"])
            self.assertEqual(row["provenance"]["evidence"],
                             "injected_fixture")
        self.assertEqual(out["pass_window"]["scan_step_seconds"],
                         30)

    def test_iss_fallback_named_no_fake_passes(self):
        def fetch_down(url):
            if "celestrak" in url:
                raise ConnectionError("elements down")
            return fetch(url)
        out = space_observatory(
            "iss", latitude=6.45, longitude=3.39,
            _fetch=fetch_down, _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertEqual(out["mode"], "position_fallback")
        self.assertIsNone(out["passes"])
        self.assertIn("not faked", out["passes_note"])
        self.assertIn("wheretheiss", out["provenance"]["rung"])

    def test_iss_stale_elements_passes_refused(self):
        stale = [dict(ELEMENTS[0],
                      EPOCH="2026-12-10T00:00:00")]
        out = space_observatory(
            "iss", latitude=6.45, longitude=3.39,
            _fetch=lambda url: stale, _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertIsNone(out["passes"])
        self.assertIn("refused", out["passes_note"])
        self.assertIn("stale_elements_warning", out)

    def test_iss_bad_point_and_caps_refused(self):
        self.assertFalse(call("iss", latitude=999,
                              longitude=3.39)["ok"])
        self.assertFalse(call("iss", latitude=True,
                              longitude=3.39)["ok"])
        self.assertFalse(call("iss", latitude=6.45)["ok"])
        out = call("iss", latitude=6.45, longitude=3.39, hours=73)
        self.assertFalse(out["ok"])
        self.assertIn("hours", out["error"])
        out = call("iss", latitude=6.45, longitude=3.39,
                   min_elevation=81)
        self.assertFalse(out["ok"])

    def test_launches_rows_countdown_provenance(self):
        out = call("launches", limit=2)
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 2)
        self.assertEqual(out["total_upcoming"], 469)
        first = out["launches"][0]
        self.assertEqual(first["provider"],
                         "China Aerospace Science and Technology "
                         "Corporation")
        self.assertEqual(first["countdown_seconds"],
                         int(datetime(2026, 12, 26, 11, 40,
                                      tzinfo=timezone.utc)
                             .timestamp() - NOW))
        self.assertEqual(first["provenance"]["evidence"],
                         "injected_fixture")
        self.assertFalse(call("launches", limit=26)["ok"])

    def test_neo_conversions_closest_diameter(self):
        out = call("neo", days=14, limit=10)
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 2)
        self.assertEqual(out["closest"]["designation"], "2026 YP")
        row = out["approaches"][1]
        self.assertAlmostEqual(row["distance_lunar"],
                               0.01 * 149597870.7 / 384400,
                               places=2)
        est = row["diameter_estimate"]
        self.assertLess(est["min_km"], est["max_km"])
        self.assertIn("estimate", est["basis"])
        self.assertEqual(row["provenance"]["evidence"],
                         "injected_fixture")

    def test_neo_caps_refused_not_clamped(self):
        self.assertFalse(call("neo", days=61)["ok"])
        self.assertFalse(call("neo", days=0)["ok"])
        self.assertFalse(call("neo", max_dist_au=1.0)["ok"])
        self.assertFalse(call("neo", sort="size")["ok"])

    def test_solar_composes_all_subrungs(self):
        out = call("solar")
        self.assertTrue(out["ok"])
        self.assertEqual(out["kp"]["latest"]["kp"], 1.0)
        self.assertEqual(out["kp_forecast"]["max_forecast_kp"],
                         5.33)
        self.assertEqual(out["solar_wind"]["proton_speed_km_s"],
                         476)
        self.assertEqual(out["imf"]["bz_gsm_nt"], -2)
        self.assertIn("southward", out["imf"]["bz_note"])
        self.assertIn("CONTINUED ALERT",
                      out["alerts"][0]["headline"])
        self.assertEqual(out["rungs_failed"], {})

    def test_solar_partial_failure_named(self):
        def fetch_partial(url):
            if "solar-wind-speed" in url:
                raise ConnectionError("wind down")
            return fetch(url)
        out = space_observatory("solar", _fetch=fetch_partial,
                                _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertIn("solar_wind", out["rungs_failed"])
        self.assertIn("kp", out)

    def test_solar_all_down_is_rung_failed(self):
        def boom(url):
            raise ConnectionError("down")
        out = space_observatory("solar", _fetch=boom,
                                _now=lambda: NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")

    def test_exoplanet_search_and_recent(self):
        out = call("exoplanet", query="TRAPPIST-1", limit=5)
        self.assertTrue(out["ok"])
        self.assertEqual(out["mode"], "search")
        self.assertAlmostEqual(out["planets"][0]["distance_ly"],
                               round(12.43 * 3.26156, 2))
        out = call("exoplanet", limit=5)
        self.assertEqual(out["mode"], "recent_discoveries")
        self.assertIsNone(out["planets"][1]["mass_earth_masses"])

    def test_exoplanet_injection_guard(self):
        out = call("exoplanet", query="x' or '1'='1")
        self.assertFalse(out["ok"])
        self.assertIn("injection guard", out["error"])
        out = call("exoplanet", query="a; drop table pscomppars")
        self.assertFalse(out["ok"])

    def test_sky_brief_composes_and_names_failures(self):
        out = call("sky_brief", latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"])
        for lane in ("iss", "solar", "neo", "launches"):
            self.assertIn(lane, out)
        self.assertEqual(out["rungs_failed"], {})

        def fetch_no_launches(url):
            if "thespacedevs" in url:
                raise ConnectionError("rate limited")
            return fetch(url)
        out = space_observatory(
            "sky_brief", latitude=6.45, longitude=3.39,
            _fetch=fetch_no_launches, _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertIn("launches", out["rungs_failed"])
        self.assertIn("iss", out)

    def test_ask_plain_words(self):
        self.assertEqual(parse_ask("where is the iss")["action"],
                         "iss")
        parsed = parse_ask("iss passes at 6.45, 3.39 next 24 hours")
        self.assertEqual(parsed["action"], "iss")
        self.assertEqual(parsed["hours"], 24)
        self.assertEqual(parsed["latitude"], 6.45)
        self.assertEqual(parse_ask("next launches")["action"],
                         "launches")
        parsed = parse_ask("asteroids near earth next 14 days")
        self.assertEqual((parsed["action"], parsed["days"]),
                         ("neo", 14))
        self.assertEqual(parse_ask("space weather")["action"],
                         "solar")
        self.assertEqual(parse_ask("aurora tonight")["action"],
                         "aurora")
        parsed = parse_ask("exoplanets for TRAPPIST-1")
        self.assertEqual(parsed["query"], "trappist-1")
        self.assertEqual(parse_ask("sky brief at 6.45, 3.39")
                         ["action"], "sky_brief")
        self.assertFalse(parse_ask("sing me a song")["ok"])
        out = call("ask", text="next launches")
        self.assertTrue(out["ok"])

    def test_rung_failure_named(self):
        def boom(url):
            raise ConnectionError("down")
        out = space_observatory("neo", _fetch=boom,
                                _now=lambda: NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("neo rung failed", out["error"])

    def test_allowlist_guard_no_network(self):
        with self.assertRaises(ValueError):
            _fetch_json("https://evil.example.com/x.json")
        with self.assertRaises(ValueError):
            _fetch_json("http://celestrak.org/x.json")

    def test_unknown_action_refused(self):
        out = call("apod")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "bad_input")

    def test_register_shape_graph_and_capabilities(self):
        class Capability(Enum):
            NET_OUT = "net.out"
            MEM_READ = "mem.read"

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")
        policy.Capability = Capability
        saved = {k: sys.modules.get(k)
                 for k in ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        captured = {}

        class StubRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def decorator(fn):
                    captured["fn"] = fn
                    return fn
                return decorator

        try:
            from nomorals.tools.space_observatory import register
            register(StubRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        self.assertEqual(captured["name"], "space_observatory")
        self.assertIs(captured["needs_brain"], False)
        self.assertEqual(captured["capability"],
                         Capability.NET_OUT)
        self.assertEqual(set(captured["action_capabilities"]),
                         set(ACTIONS))
        self.assertEqual(
            captured["action_capabilities"]["status"],
            Capability.MEM_READ)
        self.assertEqual(
            captured["action_capabilities"]["moon"],
            Capability.MEM_READ)
        self.assertEqual(
            captured["action_capabilities"]["meteors"],
            Capability.MEM_READ)
        self.assertEqual(
            captured["action_capabilities"]["satellite"],
            Capability.NET_OUT)
        self.assertEqual(
            captured["action_capabilities"]["launch_detail"],
            Capability.NET_OUT)
        graph = captured["metadata"]["graph"]
        self.assertEqual(
            set(graph),
            {"inputs", "outputs", "cost", "latency",
             "idempotency", "surfaces"})
        self.assertTrue(
            {"space.satellite", "space.moon", "space.meteors",
             "space.launch_detail", "space.planets",
             "space.eclipses", "space.stars"}
            <= set(graph["outputs"]))
        for local_action in ("planets", "eclipses", "stars"):
            self.assertEqual(
                captured["action_capabilities"][local_action],
                Capability.MEM_READ)
        self.assertEqual(graph["idempotency"], "true")
        self.assertEqual(set(graph["surfaces"]),
                         {"brain", "http"})
        self.assertTrue(captured["annotations"]["idempotent"])


class SpaceObservatorySuccessorTests(unittest.TestCase):
    """satellite / moon / meteors / launch_detail slice."""

    def test_satellite_by_norad_id(self):
        out = call("satellite", norad_id=20580)
        self.assertTrue(out["ok"])
        self.assertEqual(out["satellite"], "HST")
        self.assertEqual(out["norad_id"], 20580)
        pos = out["position"]
        self.assertTrue(-29 < pos["latitude"] < 29)
        self.assertTrue(400 < pos["altitude_km"] < 700)
        self.assertEqual(pos["orbital_regime"], "LEO")
        self.assertLess(pos["perigee_altitude_km"],
                        pos["apogee_altitude_km"])
        self.assertEqual(out["provenance"]["evidence"],
                         "injected_fixture")
        self.assertIn("CATNR=20580", out["provenance"]["rung"])
        self.assertIn("no position-only fallback",
                      out["model_note"])

    def test_satellite_alias_and_passes(self):
        out = call("satellite", query="Hubble", latitude=6.45,
                   longitude=3.39, hours=72, min_elevation=10)
        self.assertTrue(out["ok"])
        self.assertEqual(out["alias"], "hubble")
        self.assertEqual(out["norad_id"],
                         SATELLITE_ALIASES["hubble"])
        self.assertIn("elevation_deg", out["observer"])
        for row in out["passes"]:
            self.assertGreaterEqual(row["max_elevation_deg"], 10)
            self.assertEqual(row["provenance"]["evidence"],
                             "injected_fixture")

    def test_satellite_geo_regime(self):
        out = call("satellite", query="goes-16")
        self.assertTrue(out["ok"])
        self.assertIn("GEO", out["position"]["orbital_regime"])
        self.assertTrue(35000 < out["position"]["altitude_km"]
                        < 36500)

    def test_satellite_caps_and_ambiguity_refused(self):
        self.assertFalse(call("satellite")["ok"])
        out = call("satellite", query="death-star")
        self.assertFalse(out["ok"])
        self.assertIn("unknown satellite alias", out["error"])
        self.assertIn("hubble", out["error"])
        out = call("satellite", query="hubble", norad_id=25544)
        self.assertFalse(out["ok"])
        self.assertIn("conflicts", out["error"])
        self.assertFalse(call("satellite", norad_id=True)["ok"])
        self.assertFalse(call("satellite", norad_id=0)["ok"])
        self.assertFalse(call("satellite",
                              norad_id=1000000)["ok"])
        self.assertFalse(call("satellite", norad_id="20580")["ok"])
        self.assertFalse(call("satellite", norad_id=20580,
                              hours=73)["ok"])

    def test_satellite_unknown_object_named_not_invented(self):
        out = call("satellite", norad_id=999999)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("no element set", out["error"])
        self.assertIn("not invented", out["error"])

    def test_satellite_mismatched_object_refused(self):
        def fetch_wrong(url):
            return ELEMENTS  # ISS elements for a Hubble request
        out = space_observatory("satellite", norad_id=20580,
                                _fetch=fetch_wrong,
                                _now=lambda: NOW)
        self.assertFalse(out["ok"])
        self.assertIn("refusing mismatched", out["error"])

    def test_satellite_stale_passes_refused(self):
        stale = [dict(HST_ELEMENTS[0], EPOCH="2026-12-10T00:00:00")]
        out = space_observatory(
            "satellite", norad_id=20580, latitude=6.45,
            longitude=3.39, _fetch=lambda url: stale,
            _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertIsNone(out["passes"])
        self.assertIn("refused", out["passes_note"])

    def test_moon_known_eclipse_anchors(self):
        new = moon_state(datetime(2024, 4, 8, 18, 21,
                                  tzinfo=timezone.utc))
        self.assertEqual(new["phase_name"], "New Moon")
        self.assertLess(new["illumination_percent"], 1.0)
        full = moon_state(datetime(2025, 3, 14, 6, 59,
                                   tzinfo=timezone.utc))
        self.assertEqual(full["phase_name"], "Full Moon")
        self.assertGreater(full["illumination_percent"], 99.0)
        for state in (new, full):
            self.assertTrue(340000 < state["distance_km"]
                            < 410000)
            self.assertTrue(29 < state["angular_diameter_arcmin"]
                            < 34)

    def test_moon_action_local_evidence_and_observer(self):
        out = call("moon", latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"])
        # Local computation never claims fixture or live.
        self.assertEqual(out["provenance"]["evidence"],
                         "local_computed")
        self.assertEqual(out["provenance"]["network"],
                         "none claimed")
        self.assertIn("not ephemeris-grade", out["model_note"])
        events = out["next_phase_events"]
        self.assertEqual(len(events), 4)
        self.assertEqual([e["at_utc_approx"] for e in events],
                         sorted(e["at_utc_approx"]
                                for e in events))
        self.assertTrue(all(e["in_days"] > 0 for e in events))
        obs = out["observer"]
        self.assertTrue(0 <= obs["azimuth_deg"] < 360)
        self.assertTrue(-90 <= obs["elevation_deg"] <= 90)
        self.assertFalse(call("moon", latitude=999,
                              longitude=0)["ok"])

    def test_meteors_active_and_upcoming(self):
        out = call("meteors", days=90, latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"])
        self.assertEqual(out["provenance"]["evidence"],
                         "local_computed")
        by_name = {r["shower"]: r for r in out["showers"]}
        self.assertEqual(by_name["Ursids"]["status"], "active")
        self.assertIn("Ursids", out["active_now"])
        quad = by_name["Quadrantids"]
        self.assertEqual(quad["status"], "upcoming")
        self.assertEqual(quad["peak_date_approx"], "2027-01-03")
        self.assertEqual(quad["days_to_peak"], 8)
        self.assertEqual(quad["activity_window"]["start"],
                         "2026-12-28")  # year-boundary window
        self.assertEqual(quad["typical_zhr"], 110)
        self.assertIn("illumination_percent",
                      quad["moon_at_peak"])
        self.assertIn("elevation_deg", quad["radiant_now"])
        self.assertEqual(quad["provenance"]["evidence"],
                         "local_computed")
        self.assertIn("not a forecast", out["model_note"])

    def test_meteors_caps_truncation_and_zero_named(self):
        self.assertFalse(call("meteors", days=367)["ok"])
        self.assertFalse(call("meteors", days=0)["ok"])
        out = call("meteors", days=366, limit=1)
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 1)
        self.assertGreater(out["total_in_window"], 1)
        self.assertTrue(out["more_in_window_named"])
        june = datetime(2026, 6, 1, tzinfo=timezone.utc).timestamp()
        out = space_observatory("meteors", days=7,
                                _fetch=fetch, _now=lambda: june)
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 0)
        self.assertTrue(out["zero_results_named"])

    def test_launch_detail_parses_nested(self):
        out = call("launch_detail", launch_id=LAUNCH_UUID)
        self.assertTrue(out["ok"])
        self.assertEqual(out["rocket"]["configuration"],
                         "Long March 4B")
        self.assertEqual(out["mission"]["orbit_abbrev"], "SSO")
        self.assertAlmostEqual(out["pad"]["latitude"], 40.960554)
        self.assertEqual(out["probability_percent"], 90)
        desc = out["mission"]["description"]
        self.assertEqual(desc["full_chars"], 1500)
        self.assertTrue(desc["truncated_named"])
        self.assertEqual(len(desc["text"]), 1000)
        self.assertEqual(out["webcast_urls"]["count"], 7)
        self.assertTrue(out["webcast_urls"]["more_named"])
        self.assertEqual(len(out["webcast_urls"]["urls"]), 5)
        self.assertEqual(out["provenance"]["evidence"],
                         "injected_fixture")
        self.assertIn(LAUNCH_UUID, out["provenance"]["rung"])

    def test_launch_detail_id_guard_and_mismatch(self):
        for bad in ("", "517a5db1", LAUNCH_UUID + "/../upcoming",
                    "x' or '1'='1", 12345):
            out = call("launch_detail", launch_id=bad)
            self.assertFalse(out["ok"], bad)
            self.assertEqual(out["error_kind"], "bad_input")
        other = "aaaaaaaa-1234-4abc-8def-0123456789ab"
        out = call("launch_detail", launch_id=other)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("mismatched", out["error"])

    def test_ask_successor_plain_words(self):
        self.assertEqual(parse_ask("where is hubble"),
                         {"action": "satellite",
                          "query": "hubble"})
        parsed = parse_ask(
            "satellite 20580 passes at 6.45, 3.39 next 48 hours")
        self.assertEqual(parsed["action"], "satellite")
        self.assertEqual(parsed["norad_id"], 20580)
        self.assertEqual(parsed["hours"], 48)
        self.assertEqual(parse_ask("tiangong passes at 6.45, 3.39")
                         ["query"], "tiangong")
        self.assertEqual(parse_ask("moon phase")["action"], "moon")
        parsed = parse_ask("meteor showers next 60 days")
        self.assertEqual((parsed["action"], parsed["days"]),
                         ("meteors", 60))
        parsed = parse_ask(f"launch detail {LAUNCH_UUID}")
        self.assertEqual(parsed["action"], "launch_detail")
        self.assertEqual(parsed["launch_id"], LAUNCH_UUID)
        # Original routes unshadowed.
        self.assertEqual(parse_ask("where is the iss")["action"],
                         "iss")
        self.assertEqual(parse_ask("aurora tonight")["action"],
                         "aurora")
        self.assertEqual(parse_ask("next launches")["action"],
                         "launches")
        out = call("ask", text="where is hubble")
        self.assertTrue(out["ok"])
        self.assertEqual(out["satellite"], "HST")
        out = call("ask", text="moon phase")
        self.assertTrue(out["ok"])
        self.assertEqual(out["action"], "moon")

    def test_sky_brief_includes_local_moon_and_meteors(self):
        out = call("sky_brief", latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"])
        self.assertEqual(out["moon"]["provenance"]["evidence"],
                         "local_computed")
        self.assertIn("showers", out["meteors"])
        for lane in ("iss", "solar", "neo", "launches"):
            self.assertIn(lane, out)

    def test_status_and_sources_successor_surface(self):
        out = call("status")
        for action in ("satellite", "moon", "meteors",
                       "launch_detail"):
            self.assertIn(action, out["actions"])
        self.assertEqual(out["caps"]["norad_id"], "1..999999")
        self.assertIn("hubble", out["caps"]["satellite_aliases"])
        out = call("sources")
        self.assertEqual(out["satellite_aliases"]["hubble"], 20580)
        self.assertIn("moon", out["local_actions_no_network"])
        self.assertIn("meteors", out["local_actions_no_network"])



class SpaceObservatoryPlanetsEclipsesStarsTests(unittest.TestCase):
    """planets / eclipses / stars local-computation slice."""

    def test_planets_all_rows_ranges_and_provenance(self):
        out = call("planets", latitude=6.45, longitude=3.39,
                   limit=25)
        self.assertTrue(out["ok"])
        self.assertEqual([r["planet"] for r in out["planets"]],
                         ["Mercury", "Venus", "Mars", "Jupiter",
                          "Saturn", "Uranus", "Neptune"])
        by_name = {r["planet"]: r for r in out["planets"]}
        # Inferior planets can never stray far from the Sun.
        self.assertLess(by_name["Mercury"]["elongation_deg"],
                        28.5)
        self.assertLess(by_name["Venus"]["elongation_deg"], 47.5)
        for row in out["planets"]:
            self.assertTrue(0 <= row["elongation_deg"] <= 180)
            self.assertTrue(0 < row["distance_au"] < 32)
            self.assertTrue(
                0 <= row["illuminated_fraction"] <= 1)
            self.assertIn(row["tropical_zodiac_sign"],
                          ("Aries", "Taurus", "Gemini", "Cancer",
                           "Leo", "Virgo", "Libra", "Scorpius",
                           "Sagittarius", "Capricornus",
                           "Aquarius", "Pisces"))
            self.assertTrue(
                -90 <= row["observer"]["elevation_deg"] <= 90)
            self.assertEqual(row["provenance"]["evidence"],
                             "local_computed")
            self.assertEqual(row["provenance"]["network"],
                             "none claimed")
        # Outer planets are essentially fully lit from Earth.
        self.assertGreater(
            by_name["Jupiter"]["illuminated_fraction"], 0.98)
        self.assertIn("not ephemeris-grade", out["model_note"])
        self.assertIn("1800-2050", out["model_note"])

    def test_planets_opposition_anchors(self):
        # Known oppositions: elongation must approach 180 deg.
        mars = planet_state(
            "Mars", datetime(2025, 1, 16, tzinfo=timezone.utc))
        self.assertGreater(mars["elongation_deg"], 170)
        self.assertTrue(0.5 < mars["distance_au"] < 0.8)
        jupiter = planet_state(
            "Jupiter", datetime(2026, 1, 10,
                                tzinfo=timezone.utc))
        self.assertGreater(jupiter["elongation_deg"], 175)
        saturn = planet_state(
            "Saturn", datetime(2025, 9, 21,
                               tzinfo=timezone.utc))
        self.assertGreater(saturn["elongation_deg"], 170)
        # Greatest-elongation bounds over a full year of scans.
        for name, bound in (("Mercury", 28.5), ("Venus", 47.5)):
            peak = max(
                planet_state(
                    name,
                    datetime(2026, 1, 1, tzinfo=timezone.utc)
                    + timedelta(days=d))["elongation_deg"]
                for d in range(365))
            self.assertLess(peak, bound, name)
            self.assertGreater(peak, bound - 6, name)

    def test_planets_single_unknown_and_caps_refused(self):
        out = call("planets", query="Jupiter")
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["planets"][0]["planet"], "Jupiter")
        for bad in ("Pluto", "Earth", "Vulcan", "x" * 201):
            out = call("planets", query=bad)
            self.assertFalse(out["ok"], bad)
            self.assertEqual(out["error_kind"], "bad_input")
        out = call("planets", limit=3)
        self.assertEqual((out["count"], out["total"]), (3, 7))
        self.assertTrue(out["more_named"])
        self.assertFalse(call("planets", limit=26)["ok"])
        self.assertFalse(call("planets", latitude=999,
                              longitude=0)["ok"])

    def test_planets_observer_darkness_assessment(self):
        # NOW is 06:00 UTC = 07:00 in Lagos: daylight.
        out = call("planets", query="venus", latitude=6.45,
                   longitude=3.39)
        row = out["planets"][0]
        self.assertGreater(row["sun_elevation_deg"], 0)
        self.assertIn("daylight", row["darkness"])
        self.assertIn("not currently well placed",
                      row["visible_now_assessment"])
        # Midnight UTC = 01:00 Lagos: astronomical night.
        night = datetime(2026, 12, 26, 0, 0,
                         tzinfo=timezone.utc).timestamp()
        out = space_observatory(
            "planets", latitude=6.45, longitude=3.39, limit=25,
            _fetch=fetch, _now=lambda: night)
        self.assertTrue(all(
            r["darkness"] == "astronomical night"
            for r in out["planets"]))
        self.assertTrue(any(
            r["observer"]["above_horizon"]
            for r in out["planets"]))

    def test_eclipses_known_2024_2025_catalog_dates(self):
        start = datetime(2024, 1, 1,
                         tzinfo=timezone.utc).timestamp()
        out = space_observatory(
            "eclipses", days=730, limit=25, _fetch=fetch,
            _now=lambda: start)
        self.assertTrue(out["ok"])
        got = [(r["syzygy_utc_approx"][:10], r["kind"])
               for r in out["eclipses"]]
        # The eight real eclipses of 2024-2025, no false rows.
        self.assertEqual(got, [
            ("2024-03-25", "lunar"), ("2024-04-08", "solar"),
            ("2024-09-18", "lunar"), ("2024-10-02", "solar"),
            ("2025-03-14", "lunar"), ("2025-03-29", "solar"),
            ("2025-09-07", "lunar"), ("2025-09-21", "solar"),
        ])
        total = out["eclipses"][1]
        self.assertIn("total", total["candidate_type_approx"])
        annular = out["eclipses"][3]
        self.assertIn("annular",
                      annular["candidate_type_approx"])
        for row in out["eclipses"]:
            self.assertLessEqual(
                abs(row["moon_ecliptic_latitude_deg"]), 1.40)
            self.assertEqual(row["provenance"]["evidence"],
                             "local_computed")
        self.assertIn("NOT an eclipse catalog",
                      out["model_note"])
        self.assertGreater(out["syzygies_scanned"], 40)

    def test_eclipses_2026_2027_and_kind_filter(self):
        start = datetime(2026, 1, 1,
                         tzinfo=timezone.utc).timestamp()
        out = space_observatory(
            "eclipses", days=730, limit=25, _fetch=fetch,
            _now=lambda: start)
        dates = [r["syzygy_utc_approx"][:10]
                 for r in out["eclipses"]]
        self.assertEqual(dates, [
            "2026-02-17", "2026-03-03", "2026-08-12",
            "2026-08-28", "2027-02-06", "2027-02-20",
            "2027-08-02", "2027-08-17"])
        solar = space_observatory(
            "eclipses", query="solar", days=730, limit=25,
            _fetch=fetch, _now=lambda: start)
        self.assertTrue(all(r["kind"] == "solar"
                            for r in solar["eclipses"]))
        self.assertEqual(solar["total_candidates"], 4)
        luxor = [r for r in solar["eclipses"]
                 if r["syzygy_utc_approx"].startswith(
                     "2027-08-02")][0]
        self.assertIn("total", luxor["candidate_type_approx"])
        lunar = space_observatory(
            "eclipses", query="lunar", days=730, limit=25,
            _fetch=fetch, _now=lambda: start)
        self.assertTrue(all(r["kind"] == "lunar"
                            for r in lunar["eclipses"]))

    def test_eclipses_caps_bad_kind_truncation_zero(self):
        self.assertFalse(call("eclipses", days=1096)["ok"])
        self.assertFalse(call("eclipses", days=0)["ok"])
        self.assertFalse(call("eclipses", days=True)["ok"])
        out = call("eclipses", query="annular", days=730)
        self.assertFalse(out["ok"])
        self.assertIn("'solar' or 'lunar'", out["error"])
        out = call("eclipses", days=730, limit=2)
        self.assertEqual(out["count"], 2)
        self.assertGreater(out["total_candidates"], 2)
        self.assertTrue(out["more_named"])
        out = call("eclipses", days=14)
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 0)
        self.assertTrue(out["zero_results_named"])

    def test_eclipses_observer_at_syzygy(self):
        out = call("eclipses", days=730, limit=3,
                   latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"])
        for row in out["eclipses"]:
            obs = row["observer_at_syzygy"]
            self.assertIn(obs["body"], ("sun", "moon"))
            self.assertEqual(
                obs["body"],
                "sun" if row["kind"] == "solar" else "moon")
            self.assertTrue(-90 <= obs["elevation_deg"] <= 90)
            self.assertIn("not computed", obs["note"])

    def test_stars_brightest_order_and_catalog(self):
        out = call("stars", limit=10, latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"])
        self.assertEqual(out["catalog_size"], 40)
        self.assertEqual(out["total_matched"], 40)
        self.assertTrue(out["more_named"])
        mags = [r["visual_magnitude"] for r in out["stars"]]
        self.assertEqual(mags, sorted(mags))
        self.assertEqual(out["stars"][0]["star"], "Sirius")
        self.assertEqual(out["stars"][0]["visual_magnitude"],
                         -1.46)
        for row in out["stars"]:
            self.assertTrue(
                -90 <= row["observer"]["elevation_deg"] <= 90)
            self.assertEqual(row["provenance"]["evidence"],
                             "local_computed")
        self.assertIn("precessed approximately",
                      out["model_note"])

    def test_stars_search_constellation_name_unknown(self):
        out = call("stars", query="orion", limit=25)
        self.assertEqual(out["total_matched"], 5)
        self.assertEqual(
            {r["star"] for r in out["stars"]},
            {"Rigel", "Betelgeuse", "Bellatrix", "Alnilam",
             "Alnitak"})
        out = call("stars", query="Sirius")
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["stars"][0]["constellation"],
                         "Canis Major")
        self.assertTrue(8 < out["stars"][0]
                        ["distance_ly_approx"] < 9)
        out = call("stars", query="death star")
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 0)
        self.assertTrue(out["zero_results_named"])
        self.assertIn("40 brightest", out["zero_note"])
        self.assertFalse(call("stars", query="x" * 201)["ok"])
        self.assertFalse(call("stars", limit=0)["ok"])

    def test_stars_precession_and_variable_note(self):
        out = call("stars", query="polaris")
        row = out["stars"][0]
        self.assertGreater(row["declination_deg_date"], 89.0)
        # Precession J2000->2026 shifts a mid-declination
        # star by well under a degree, but not by zero
        # (Polaris itself swings fast in RA near the pole).
        vega = call("stars", query="vega")["stars"][0]
        shift = abs(vega["right_ascension_hours_date"]
                    - vega["right_ascension_hours_j2000"])
        self.assertTrue(0 < shift < 0.2)
        out = call("stars", query="betelgeuse")
        self.assertIn("variable",
                      out["stars"][0]["magnitude_note"])
        out = call("stars", query="vega")
        self.assertIsNone(out["stars"][0]["magnitude_note"])

    def test_ask_planets_eclipses_stars_plain_words(self):
        self.assertEqual(parse_ask("where is jupiter"),
                         {"action": "planets",
                          "query": "jupiter"})
        parsed = parse_ask("planets tonight at 6.45, 3.39")
        self.assertEqual(parsed["action"], "planets")
        self.assertEqual(parsed["latitude"], 6.45)
        self.assertEqual(parse_ask("next eclipse"),
                         {"action": "eclipses", "days": 730})
        parsed = parse_ask("solar eclipses next 365 days")
        self.assertEqual((parsed["action"], parsed["query"],
                          parsed["days"]),
                         ("eclipses", "solar", 365))
        # Lunar/solar eclipse must not be shadowed by the
        # moon/solar routes.
        self.assertEqual(parse_ask("lunar eclipse")["action"],
                         "eclipses")
        parsed = parse_ask("bright stars at 6.45, 3.39")
        self.assertEqual(parsed["action"], "stars")
        self.assertEqual(parse_ask("stars in orion"),
                         {"action": "stars", "query": "orion"})
        self.assertEqual(parse_ask("where is sirius"),
                         {"action": "stars", "query": "sirius"})
        # Earlier routes unshadowed.
        self.assertEqual(parse_ask("where is the iss")["action"],
                         "iss")
        self.assertEqual(parse_ask("aurora tonight")["action"],
                         "aurora")
        self.assertEqual(parse_ask("moon phase")["action"],
                         "moon")
        self.assertEqual(
            parse_ask("exoplanets for TRAPPIST-1")["action"],
            "exoplanet")
        self.assertEqual(parse_ask("recent planets")["action"],
                         "exoplanet")
        self.assertEqual(parse_ask("where is hubble")["action"],
                         "satellite")
        out = call("ask", text="where is jupiter")
        self.assertTrue(out["ok"])
        self.assertEqual(out["planets"][0]["planet"], "Jupiter")
        out = call("ask", text="next eclipse")
        self.assertTrue(out["ok"])
        self.assertGreater(out["total_candidates"], 0)
        out = call("ask", text="stars in orion")
        self.assertTrue(out["ok"])
        self.assertEqual(out["total_matched"], 5)

    def test_sky_brief_includes_planets_eclipses_stars(self):
        out = call("sky_brief", latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"])
        for lane in ("planets", "eclipses", "stars"):
            self.assertIn(lane, out)
            self.assertEqual(
                out[lane]["provenance"]["evidence"],
                "local_computed")
        self.assertEqual(out["planets"]["count"], 7)
        self.assertGreater(out["eclipses"]["total_candidates"],
                           0)
        self.assertEqual(out["stars"]["count"], 10)

    def test_status_and_sources_new_surface(self):
        out = call("status")
        for action in ("planets", "eclipses", "stars"):
            self.assertIn(action, out["actions"])
        self.assertEqual(out["caps"]["eclipse_days"],
                         "1..1095")
        self.assertIn("Jupiter", out["caps"]["planets"])
        self.assertEqual(out["caps"]["bright_stars_catalog"],
                         40)
        out = call("sources")
        for action in ("planets", "eclipses", "stars"):
            self.assertIn(action,
                          out["local_actions_no_network"])
            self.assertIsNone(out["rungs"][action])


class SpaceObservatorySkyCatalogSunSeasonsTests(unittest.TestCase):
    """constellations / deep_sky / sun / seasons local slice."""

    def test_constellations_catalog_and_observer_sort(self):
        out = call("constellations", limit=25, latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"])
        self.assertEqual(out["catalog_size"], 39)
        self.assertEqual(out["iau_total"], 88)
        self.assertEqual(out["total_matched"], 39)
        self.assertTrue(out["more_named"])
        elevations = [r["observer"]["elevation_deg"]
                      for r in out["constellations"]]
        self.assertEqual(elevations,
                         sorted(elevations, reverse=True))
        for row in out["constellations"]:
            self.assertTrue(
                0 < row["area_sq_deg_approx"] < 1400)
            self.assertIn(row["best_evening_month_approx"],
                          ("January", "February", "March",
                           "April", "May", "June", "July",
                           "August", "September", "October",
                           "November", "December"))
            self.assertEqual(row["provenance"]["evidence"],
                             "local_computed")
        self.assertIn("NOT IAU", out["model_note"])

    def test_constellations_search_zero_and_caps(self):
        out = call("constellations", query="orion",
                   latitude=6.45, longitude=3.39)
        self.assertEqual(out["count"], 1)
        row = out["constellations"][0]
        self.assertEqual(row["brightest_star"], "Rigel")
        self.assertEqual(row["best_evening_month_approx"],
                         "December")
        self.assertFalse(row["centre_circumpolar"])
        self.assertFalse(row["centre_never_rises"])
        out = call("constellations", query="UMa")
        self.assertEqual(out["constellations"][0]
                         ["constellation"], "Ursa Major")
        # Southern centre never rises from far-north latitude;
        # Ursa Minor centre is circumpolar from Lagos-north
        # latitudes well above the equator.
        out = call("constellations", query="crux",
                   latitude=80.0, longitude=0.0)
        self.assertTrue(out["constellations"][0]
                        ["centre_never_rises"])
        out = call("constellations", query="ursa minor",
                   latitude=51.5, longitude=0.0)
        self.assertTrue(out["constellations"][0]
                        ["centre_circumpolar"])
        out = call("constellations", query="krypton")
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 0)
        self.assertTrue(out["zero_results_named"])
        self.assertIn("88 IAU", out["zero_note"])
        self.assertFalse(call("constellations",
                              query="x" * 201)["ok"])
        self.assertFalse(call("constellations", limit=26)["ok"])
        self.assertFalse(call("constellations", latitude=6.45)
                         ["ok"])

    def test_deep_sky_catalog_order_and_moon(self):
        out = call("deep_sky", limit=25, latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"])
        self.assertEqual(out["catalog_size"], 36)
        self.assertEqual(out["messier_total"], 110)
        mags = [r["visual_magnitude_approx"]
                for r in out["deep_sky"]]
        self.assertEqual(mags, sorted(mags))
        self.assertEqual(out["deep_sky"][0]["designation"],
                         "M45")
        for row in out["deep_sky"]:
            self.assertTrue(
                0 <= row["moon_separation_deg_approx"] <= 180)
            self.assertTrue(
                0 <= row["moon_illumination_percent"] <= 100)
            self.assertGreater(row["distance_ly_approx"], 0)
            self.assertEqual(row["provenance"]["evidence"],
                             "local_computed")
        self.assertIn("36 of", out["model_note"])

    def test_deep_sky_search_designation_type_zero(self):
        out = call("deep_sky", query="M31")
        self.assertEqual(out["count"], 1)
        row = out["deep_sky"][0]
        self.assertEqual(row["name"], "Andromeda Galaxy")
        self.assertGreater(row["distance_ly_approx"], 2_000_000)
        out = call("deep_sky", query="galaxy", limit=25)
        self.assertGreaterEqual(out["total_matched"], 10)
        self.assertTrue(all("galaxy" in r["type"]
                            for r in out["deep_sky"]))
        out = call("deep_sky", query="orion")
        self.assertEqual([r["designation"]
                          for r in out["deep_sky"]], ["M42"])
        out = call("deep_sky", query="globular cluster",
                   limit=25)
        self.assertTrue(all(r["type"] == "globular cluster"
                            for r in out["deep_sky"]))
        self.assertGreaterEqual(out["total_matched"], 5)
        out = call("deep_sky", query="m999")
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 0)
        self.assertTrue(out["zero_results_named"])
        self.assertFalse(call("deep_sky", limit=0)["ok"])
        self.assertFalse(call("deep_sky", query="x" * 201)
                         ["ok"])

    def test_sun_position_and_equation_of_time_anchors(self):
        # Known equation-of-time extrema: about -14 min near
        # Feb 11, about +16 min near Nov 3 (sundial vs clock).
        for (month, day), lo, hi in (((2, 11), -16, -12),
                                     ((11, 3), 14, 18)):
            ts = datetime(2026, month, day, 12,
                          tzinfo=timezone.utc).timestamp()
            out = space_observatory("sun", _fetch=fetch,
                                    _now=lambda ts=ts: ts)
            self.assertTrue(lo < out[
                "equation_of_time_minutes_approx"] < hi,
                (month, out["equation_of_time_minutes_approx"]))
        # Solstice declinations approach +/- obliquity.
        for (month, day), sign in (((6, 21), 1), ((12, 21), -1)):
            ts = datetime(2026, month, day, 12,
                          tzinfo=timezone.utc).timestamp()
            out = space_observatory("sun", _fetch=fetch,
                                    _now=lambda ts=ts: ts)
            self.assertTrue(
                23.0 < sign * out["declination_deg"] < 23.6)
            self.assertTrue(0.98 < out["distance_au"] < 1.02)
            self.assertTrue(
                31 < out["angular_diameter_arcmin"] < 33)
            self.assertEqual(
                out["subsolar_point"]["latitude_deg"],
                out["declination_deg"])
            self.assertEqual(out["provenance"]["evidence"],
                             "local_computed")
        self.assertIn("never look at the Sun",
                      out["model_note"])

    def test_sun_day_lagos_and_equator(self):
        out = call("sun", latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"])
        day = out["day"]
        self.assertEqual(day["utc_date"], "2026-12-26")
        self.assertTrue(day["sunrise_utc_approx"]
                        .startswith("2026-12-26T05:"))
        self.assertTrue(day["sunset_utc_approx"]
                        .startswith("2026-12-26T17:"))
        # December day in Lagos is shorter than June day.
        self.assertTrue(11.4 < day["day_length_hours_approx"]
                        < 12.0)
        self.assertTrue(55 < day["max_elevation_deg"] < 65)
        for label in ("civil_twilight", "nautical_twilight",
                      "astronomical_twilight"):
            self.assertEqual(
                len(day["crossings_utc_approx"][label]), 2,
                label)
        self.assertIn("normal", day["regime"])
        ts = datetime(2026, 3, 20, 12,
                      tzinfo=timezone.utc).timestamp()
        out = space_observatory("sun", latitude=0.0,
                                longitude=0.0, _fetch=fetch,
                                _now=lambda: ts)
        # Equator at equinox: ~12h07 with the -0.833 deg
        # threshold, Sun essentially overhead at noon.
        self.assertTrue(12.0 < out["day"]
                        ["day_length_hours_approx"] < 12.3)
        self.assertGreater(out["day"]["max_elevation_deg"], 85)

    def test_sun_polar_day_night_and_white_nights_named(self):
        cases = ((80.0, 6, "polar day"),
                 (80.0, 12, "polar night"),
                 (-80.0, 12, "polar day"),
                 (65.0, 6, "no astronomical night"))
        for lat, month, regime in cases:
            ts = datetime(2026, month, 21, 12,
                          tzinfo=timezone.utc).timestamp()
            out = space_observatory(
                "sun", latitude=lat, longitude=0.0,
                _fetch=fetch, _now=lambda ts=ts: ts)
            self.assertIn(regime, out["day"]["regime"],
                          (lat, month, out["day"]))
            if "polar" in regime:
                self.assertIsNone(
                    out["day"]["day_length_hours_approx"])
                self.assertIsNone(
                    out["day"]["sunrise_utc_approx"])
        self.assertFalse(call("sun", latitude=91,
                              longitude=0)["ok"])
        self.assertFalse(call("sun", longitude=3.39)["ok"])

    def test_seasons_known_2026_instants(self):
        start = datetime(2026, 1, 1,
                         tzinfo=timezone.utc).timestamp()
        out = space_observatory("seasons", days=400, limit=25,
                                _fetch=fetch,
                                _now=lambda: start)
        self.assertTrue(out["ok"])
        got = [(r["event"], r["at_utc_approx"][:10])
               for r in out["events"]]
        # Known 2026 calendar: perihelion Jan 3, March
        # equinox Mar 20, June solstice Jun 21, aphelion
        # Jul 6 (model Jul 5-6), September equinox Sep 23,
        # December solstice Dec 21.
        self.assertEqual(got[:6], [
            ("Perihelion", "2026-01-03"),
            ("March equinox", "2026-03-20"),
            ("June solstice", "2026-06-21"),
            ("Aphelion", "2026-07-05"),
            ("September equinox", "2026-09-23"),
            ("December solstice", "2026-12-21"),
        ])
        by_event = {r["event"]: r for r in out["events"]}
        self.assertTrue(0.982 < by_event["Perihelion"]
                        ["earth_sun_distance_au"] < 0.985)
        self.assertTrue(1.015 < by_event["Aphelion"]
                        ["earth_sun_distance_au"] < 1.018)
        self.assertEqual(by_event["June solstice"]
                         ["season_starting_northern"], "summer")
        self.assertEqual(by_event["June solstice"]
                         ["season_starting_southern"], "winter")
        for row in out["events"]:
            self.assertEqual(row["provenance"]["evidence"],
                             "local_computed")
        self.assertIn("not an almanac", out["model_note"])

    def test_seasons_current_filter_caps_zero(self):
        out = call("seasons", days=400, limit=25)
        current = out["current_astronomical_season"]
        self.assertEqual(current["northern_hemisphere"],
                         "winter")
        self.assertEqual(current["southern_hemisphere"],
                         "summer")
        self.assertEqual(out["events"][0]["event"],
                         "Perihelion")
        out = call("seasons", query="solstice", days=400,
                   limit=25)
        self.assertTrue(all(r["kind"] == "solstice"
                            for r in out["events"]))
        self.assertEqual(out["total_events"], 2)
        out = call("seasons", query="equinox", days=400,
                   limit=25)
        self.assertEqual(out["total_events"], 2)
        self.assertFalse(call("seasons", query="monsoon")
                         ["ok"])
        self.assertFalse(call("seasons", days=1096)["ok"])
        self.assertFalse(call("seasons", days=0)["ok"])
        self.assertFalse(call("seasons", days=True)["ok"])
        out = call("seasons", days=7)
        self.assertTrue(out["ok"])
        # Perihelion is ~9 days after NOW, so a 7-day window
        # is honestly empty.
        self.assertEqual(out["count"], 0)
        self.assertTrue(out["zero_results_named"])

    def test_ask_constellations_deep_sky_sun_seasons(self):
        parsed = parse_ask(
            "constellations tonight at 6.45, 3.39")
        self.assertEqual(parsed["action"], "constellations")
        self.assertEqual(parsed["latitude"], 6.45)
        self.assertEqual(parse_ask("constellation orion"),
                         {"action": "constellations",
                          "query": "orion"})
        self.assertEqual(
            parse_ask("is orion up at 6.45, 3.39")["action"],
            "constellations")
        parsed = parse_ask("deep sky tonight at 6.45, 3.39")
        self.assertEqual(parsed["action"], "deep_sky")
        self.assertEqual(parse_ask("messier 31"),
                         {"action": "deep_sky", "query": "m31"})
        self.assertEqual(parse_ask("m42")["query"], "m42")
        self.assertEqual(parse_ask("andromeda galaxy")
                         ["action"], "deep_sky")
        self.assertEqual(parse_ask("pleiades")["action"],
                         "deep_sky")
        self.assertEqual(parse_ask("galaxies tonight"),
                         {"action": "deep_sky",
                          "query": "galaxy"})
        parsed = parse_ask("sunrise at 6.45, 3.39")
        self.assertEqual((parsed["action"],
                          parsed["latitude"]),
                         ("sun", 6.45))
        self.assertEqual(parse_ask("day length at 6.45, 3.39")
                         ["action"], "sun")
        self.assertEqual(parse_ask("where is the sun")
                         ["action"], "sun")
        self.assertEqual(parse_ask("next solstice"),
                         {"action": "seasons", "days": 400,
                          "query": "solstice"})
        self.assertEqual(parse_ask("when is the equinox")
                         ["query"], "equinox")
        self.assertEqual(parse_ask("perihelion")["query"],
                         "perihelion")
        # Earlier routes unshadowed.
        self.assertEqual(parse_ask("stars in orion"),
                         {"action": "stars", "query": "orion"})
        self.assertEqual(parse_ask("solar eclipse")["action"],
                         "eclipses")
        self.assertEqual(parse_ask("space weather")["action"],
                         "solar")
        self.assertEqual(parse_ask("moon phase")["action"],
                         "moon")
        self.assertEqual(parse_ask("where is jupiter")
                         ["action"], "planets")
        self.assertEqual(parse_ask("aurora tonight")["action"],
                         "aurora")
        self.assertEqual(
            parse_ask("meteor showers next 60 days")["action"],
            "meteors")
        self.assertEqual(parse_ask("where is sirius")["action"],
                         "stars")
        out = call("ask", text="messier 31")
        self.assertTrue(out["ok"])
        self.assertEqual(out["deep_sky"][0]["designation"],
                         "M31")
        out = call("ask", text="next solstice")
        self.assertTrue(out["ok"])
        self.assertEqual(out["events"][0]["kind"], "solstice")
        out = call("ask", text="sunrise at 6.45, 3.39")
        self.assertTrue(out["ok"])
        self.assertIsNotNone(out["day"]["sunrise_utc_approx"])

    def test_sky_brief_includes_new_local_lanes(self):
        out = call("sky_brief", latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"])
        for lane in ("constellations", "deep_sky", "sun",
                     "seasons"):
            self.assertIn(lane, out)
            self.assertEqual(
                out[lane]["provenance"]["evidence"],
                "local_computed", lane)
        self.assertEqual(out["constellations"]["count"], 10)
        self.assertEqual(out["deep_sky"]["count"], 10)
        self.assertIsNotNone(out["sun"]["day"]
                             ["sunrise_utc_approx"])
        self.assertGreater(out["seasons"]["total_events"], 0)

    def test_status_and_sources_new_surface(self):
        out = call("status")
        for action in ("constellations", "deep_sky", "sun",
                       "seasons"):
            self.assertIn(action, out["actions"])
        self.assertEqual(out["caps"]["season_days"],
                         "1..1095")
        self.assertEqual(out["caps"]["constellations_catalog"],
                         "39 of 88")
        self.assertEqual(out["caps"]["deep_sky_catalog"],
                         "36 of 110")
        out = call("sources")
        for action in ("constellations", "deep_sky", "sun",
                       "seasons"):
            self.assertIn(action,
                          out["local_actions_no_network"])
            self.assertIsNone(out["rungs"][action])
        # No new hosts: allowlist unchanged from predecessor.
        self.assertEqual(out["allowed_hosts"], [
            "api.wheretheiss.at", "celestrak.org",
            "exoplanetarchive.ipac.caltech.edu",
            "ll.thespacedevs.com", "services.swpc.noaa.gov",
            "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor10Tests(unittest.TestCase):
    """electron_flux / geomagnetic_dst / fireballs.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from SWPC integral-electrons / kyoto-dst
    and JPL fireball.api; injected evidence must read
    injected_fixture, never live.
    """

    def test_electron_flux_peak_charging_count(self):
        out = call("electron_flux", hours=24, limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["energy_band"], ">=2 MeV")
        self.assertEqual(out["matched_in_window"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 2)
        self.assertEqual(out["latest"]["flux_pfu"], 2500.0)
        self.assertEqual(out["peak"]["flux_pfu"], 2500.0)
        self.assertEqual(out["mean_flux_pfu"], 1500.0)
        self.assertEqual(
            out["samples_at_or_above_charging_threshold"],
            2)
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["samples"][0]["provenance"]["evidence"],
            "injected_fixture")
        limited = call("electron_flux", hours=24, limit=1)
        self.assertTrue(limited["more_named"])
        self.assertEqual(limited["samples"][-1]["flux_pfu"],
                         2500.0)

    def test_electron_flux_caps_and_band_guard(self):
        self.assertFalse(call("electron_flux", hours=25)["ok"])
        self.assertFalse(call("electron_flux", hours=0)["ok"])
        self.assertFalse(call(
            "electron_flux", query=">=0.8 MeV")["ok"])
        self.assertFalse(call(
            "electron_flux", query="x" * 201)["ok"])

    def test_geomagnetic_dst_storm_class_derived(self):
        out = call("geomagnetic_dst", days=7, limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_in_window"], 4)
        self.assertEqual(out["skipped_malformed_rows"], 2)
        self.assertEqual(out["latest"]["dst_nt"], -45.0)
        self.assertEqual(out["minimum"]["dst_nt"], -120.0)
        self.assertEqual(out["mean_dst_nt"], -63.75)
        self.assertEqual(
            out["hours_at_or_below_minus_50nt"], 2)
        self.assertEqual(
            out["latest_storm_class_derived"], "weak")
        self.assertEqual(
            out["minimum_storm_class_derived"], "strong")
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["samples"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_geomagnetic_dst_caps_refused(self):
        self.assertFalse(call("geomagnetic_dst", days=8)["ok"])
        self.assertFalse(call("geomagnetic_dst", days=0)["ok"])
        self.assertFalse(call(
            "geomagnetic_dst", days=True)["ok"])

    def test_fireballs_window_sort_null_velocity(self):
        out = call("fireballs", days=365, limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_in_window"], 2)
        self.assertEqual(out["outside_window_rows"], 1)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["api_page_bound"], 100)
        newest = out["fireballs"][0]
        self.assertEqual(newest["date_utc"],
                         "2026-12-20T11:26:13Z")
        self.assertIsNone(newest["velocity_km_s"])
        self.assertEqual(newest["latitude"], 10.0)
        self.assertEqual(newest["longitude"], 20.0)
        southern = out["fireballs"][1]
        self.assertEqual(southern["latitude"], -41.8)
        self.assertEqual(southern["longitude"], -173.1)
        self.assertEqual(out["max_impact_energy_kt"], 0.9)
        self.assertAlmostEqual(
            out["total_impact_energy_kt"], 1.08)
        self.assertEqual(out["with_velocity"], 1)
        self.assertIn("never invented", out["note"])
        self.assertEqual(
            newest["provenance"]["evidence"],
            "injected_fixture")
        by_energy = call("fireballs", days=365,
                         sort="energy")
        self.assertEqual(
            by_energy["fireballs"][0]["impact_energy_kt"],
            0.9)
        limited = call("fireballs", days=365, limit=1)
        self.assertTrue(limited["more_named"])
        wide = call("fireballs", days=3660, limit=10)
        self.assertEqual(wide["matched_in_window"], 3)

    def test_fireballs_caps_and_sort_guard(self):
        self.assertFalse(call("fireballs", days=3661)["ok"])
        self.assertFalse(call("fireballs", days=0)["ok"])
        self.assertFalse(call(
            "fireballs", sort="loud")["ok"])

    def test_ask_parity_successor10(self):
        self.assertEqual(
            parse_ask("electron flux last 24 hours"),
            {"action": "electron_flux", "hours": 24})
        self.assertEqual(
            parse_ask("electron flux last 6 hours"),
            {"action": "electron_flux", "hours": 6})
        self.assertEqual(
            parse_ask("dst index last 7 days"),
            {"action": "geomagnetic_dst", "days": 7})
        self.assertEqual(
            parse_ask("fireballs last 365 days"),
            {"action": "fireballs", "days": 365,
             "sort": "date"})
        self.assertEqual(
            parse_ask("biggest fireballs last 90 days"),
            {"action": "fireballs", "days": 90,
             "sort": "energy"})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("proton flux last 24 hours")["action"],
            "proton_flux")
        self.assertEqual(
            parse_ask("solar flares last 24 hours")["action"],
            "flare_activity")
        self.assertEqual(parse_ask("space weather")["action"],
                         "solar")
        self.assertEqual(
            parse_ask("satellite group stations")["action"],
            "satellite_group")
        out = call("ask", text="dst index last 7 days")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor10_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("electron_flux", "geomagnetic_dst",
                     "fireballs", "proton_flux"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        out = call("status")
        for action in ("electron_flux", "geomagnetic_dst",
                       "fireballs"):
            self.assertIn(action, out["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(out["caps"]["electron_hours"],
                         "1..24")
        self.assertEqual(out["caps"]["electron_bands"],
                         [">=2 MeV"])
        self.assertEqual(out["caps"]["dst_days"], "1..7")
        self.assertEqual(out["caps"]["fireball_days"],
                         "1..3660")
        out = call("sources")
        for action in ("electron_flux", "geomagnetic_dst",
                       "fireballs"):
            self.assertIn(action, out["sources"])
            self.assertNotIn(
                action, out["local_actions_no_network"])
        # No new hosts, no keys.
        self.assertEqual(
            sorted(out["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com", "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        for output in ("space.electron_flux",
                       "space.geomagnetic_dst",
                       "space.fireballs"):
            self.assertIn(output, graph["outputs"])
        self.assertFalse(captured["needs_brain"])
        for action in ("electron_flux", "geomagnetic_dst",
                       "fireballs"):
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
        self.assertIn("electron flux",
                      captured["description"])
        self.assertIn("fireball", captured["description"])


class SpaceObservatorySuccessor11Tests(unittest.TestCase):
    """goes_magnetometer / solar_radio_flux / noaa_scales.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from SWPC magnetometers-1-day,
    f107_cm_flux and noaa-scales; injected evidence
    must read injected_fixture, never live.
    """

    def test_magnetometer_mean_range_arcjet(self):
        out = call("goes_magnetometer", hours=24, limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_in_window"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 2)
        self.assertEqual(out["latest"]["total_nt"], 100.0)
        self.assertIsNone(out["latest"]["arcjet_flag"])
        self.assertEqual(out["min_total_nt"], 80.0)
        self.assertEqual(out["max_total_nt"], 100.0)
        self.assertEqual(out["mean_total_nt_derived"], 90.0)
        self.assertEqual(out["total_range_nt_derived"], 20.0)
        self.assertEqual(out["arcjet_flagged_samples"], 1)
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["samples"][0]["provenance"]["evidence"],
            "injected_fixture")
        limited = call("goes_magnetometer", hours=24,
                       limit=1)
        self.assertTrue(limited["more_named"])
        self.assertEqual(
            limited["samples"][-1]["total_nt"], 100.0)

    def test_magnetometer_caps_refused(self):
        self.assertFalse(
            call("goes_magnetometer", hours=25)["ok"])
        self.assertFalse(
            call("goes_magnetometer", hours=0)["ok"])
        self.assertFalse(
            call("goes_magnetometer", hours=True)["ok"])

    def test_radio_flux_schedule_null_mean(self):
        out = call("solar_radio_flux", days=30, limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_in_window"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 2)
        self.assertEqual(out["latest"]["flux_sfu"], 110.0)
        self.assertIsNone(
            out["latest"]["ninety_day_mean_sfu"])
        self.assertEqual(out["max_flux_sfu"], 110.0)
        self.assertEqual(out["mean_flux_sfu_derived"], 100.0)
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["samples"][0]["provenance"]["evidence"],
            "injected_fixture")
        noon = call("solar_radio_flux", query="noon",
                    days=30, limit=10)
        self.assertEqual(noon["matched_in_window"], 1)
        self.assertEqual(noon["other_schedule_rows"], 2)
        self.assertEqual(
            noon["latest"]["ninety_day_mean_sfu"], 110.0)

    def test_radio_flux_caps_and_schedule_guard(self):
        self.assertFalse(
            call("solar_radio_flux", days=61)["ok"])
        self.assertFalse(
            call("solar_radio_flux", days=0)["ok"])
        self.assertFalse(call(
            "solar_radio_flux", query="midnight")["ok"])
        self.assertFalse(call(
            "solar_radio_flux", query="x" * 201)["ok"])

    def test_noaa_scales_views_nulls_maxima(self):
        out = call("noaa_scales", limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched"], 4)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(
            [r["day_offset"] for r in out["days"]],
            [-1, 0, 1, 2])
        self.assertEqual(out["current"]["g"]["scale"], "1")
        forecast = call("noaa_scales", query="forecast",
                        limit=10)
        self.assertEqual(forecast["matched"], 2)
        self.assertIsNone(forecast["current"])
        self.assertIsNone(
            forecast["days"][0]["r"]["scale"])
        self.assertEqual(
            forecast["days"][0]["r"]
            ["minor_probability_percent"], 10.0)
        self.assertEqual(
            out["max_forecast_g_scale_derived"], 3.0)
        self.assertEqual(out["max_g_scale_derived"], 3.0)
        self.assertEqual(out["max_r_scale_derived"], 1.0)
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["days"][0]["provenance"]["evidence"],
            "injected_fixture")
        limited = call("noaa_scales", limit=2)
        self.assertTrue(limited["more_named"])
        self.assertEqual(limited["count"], 2)

    def test_noaa_scales_view_guard(self):
        self.assertFalse(
            call("noaa_scales", query="loud")["ok"])
        self.assertFalse(
            call("noaa_scales", query="x" * 201)["ok"])
        current = call("noaa_scales", query="current")
        self.assertEqual(current["matched"], 1)

    def test_ask_parity_successor11(self):
        self.assertEqual(
            parse_ask("goes magnetometer last 24 hours"),
            {"action": "goes_magnetometer", "hours": 24})
        self.assertEqual(
            parse_ask("solar radio flux last 30 days"),
            {"action": "solar_radio_flux", "days": 30,
             "query": "all"})
        self.assertEqual(
            parse_ask("f10.7 flux noon last 7 days"),
            {"action": "solar_radio_flux", "days": 7,
             "query": "noon"})
        self.assertEqual(
            parse_ask("noaa scales"),
            {"action": "noaa_scales", "query": "all"})
        self.assertEqual(
            parse_ask("noaa scales forecast"),
            {"action": "noaa_scales", "query": "forecast"})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("electron flux last 24 hours")["action"],
            "electron_flux")
        self.assertEqual(
            parse_ask("space weather alerts")["action"],
            "space_weather_alerts")
        self.assertEqual(parse_ask("space weather")["action"],
                         "solar")
        out = call("ask", text="noaa scales")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor11_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("goes_magnetometer",
                     "solar_radio_flux", "noaa_scales",
                     "electron_flux"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        out = call("status")
        for action in ("goes_magnetometer",
                       "solar_radio_flux", "noaa_scales"):
            self.assertIn(action, out["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            out["caps"]["magnetometer_hours"], "1..24")
        self.assertEqual(
            out["caps"]["radio_flux_days"], "1..60")
        self.assertEqual(
            out["caps"]["noaa_scale_views"],
            ["all", "current", "yesterday", "forecast"])
        out = call("sources")
        for action in ("goes_magnetometer",
                       "solar_radio_flux", "noaa_scales"):
            self.assertIn(action, out["sources"])
            self.assertNotIn(
                action, out["local_actions_no_network"])
        # No new hosts, no keys.
        self.assertEqual(
            sorted(out["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com", "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        for output in ("space.goes_magnetometer",
                       "space.solar_radio_flux",
                       "space.noaa_scales"):
            self.assertIn(output, graph["outputs"])
        self.assertFalse(captured["needs_brain"])
        for action in ("goes_magnetometer",
                       "solar_radio_flux", "noaa_scales"):
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
        self.assertIn("magnetometer", captured["description"])
        self.assertIn("radio flux", captured["description"])


class SpaceObservatorySuccessor12Tests(unittest.TestCase):
    """differential proton/electron flux, planetary K minute.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from SWPC differential-protons-1-day,
    differential-electrons-1-day and
    planetary_k_index_1m; injected evidence must read
    injected_fixture, never live.
    """

    def test_differential_protons_channel_yaw(self):
        out = call("differential_proton_flux", hours=24,
                   limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_in_window"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 2)
        self.assertEqual(out["latest"]["channel"], "P2A")
        self.assertIsNone(out["latest"]["yaw_flip"])
        self.assertEqual(out["max_flux"], 3.0)
        self.assertEqual(out["mean_flux_derived"], 2.0)
        self.assertEqual(out["channels_present"],
                         ["P1", "P2A"])
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["samples"][0]["provenance"]["evidence"],
            "injected_fixture")
        p1 = call("differential_proton_flux", query="p1",
                  hours=24, limit=10)
        self.assertEqual(p1["matched_in_window"], 2)
        self.assertEqual(p1["other_channel_rows"], 1)
        limited = call("differential_proton_flux", hours=24,
                       limit=1)
        self.assertTrue(limited["more_named"])

    def test_differential_protons_caps_guard(self):
        self.assertFalse(call(
            "differential_proton_flux", hours=25)["ok"])
        self.assertFalse(call(
            "differential_proton_flux", hours=True)["ok"])
        self.assertFalse(call(
            "differential_proton_flux", query="P99")["ok"])
        self.assertFalse(call(
            "differential_proton_flux",
            query="x" * 201)["ok"])

    def test_differential_electrons_energy(self):
        out = call("differential_electron_flux", hours=24,
                   limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_in_window"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["latest"]["energy"], "865 keV")
        self.assertEqual(out["max_flux"], 300.0)
        self.assertEqual(out["mean_flux_derived"], 200.0)
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["samples"][0]["provenance"]["evidence"],
            "injected_fixture")
        e134 = call("differential_electron_flux",
                    query="134 keV", hours=24, limit=10)
        self.assertEqual(e134["matched_in_window"], 2)
        self.assertEqual(e134["other_channel_rows"], 1)

    def test_differential_electrons_caps_guard(self):
        self.assertFalse(call(
            "differential_electron_flux", hours=0)["ok"])
        self.assertFalse(call(
            "differential_electron_flux", query="999")["ok"])

    def test_planetary_k_minute_derived(self):
        out = call("planetary_k_minute", hours=6, limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_in_window"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["latest"]["kp_label"], "3M")
        self.assertIsNone(out["latest"]["kp_index"])
        self.assertEqual(out["max_estimated_kp"], 5.33)
        self.assertAlmostEqual(
            out["mean_estimated_kp_derived"], 3.0)
        self.assertEqual(out["kp_ge_5_samples_derived"], 1)
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["samples"][0]["provenance"]["evidence"],
            "injected_fixture")
        limited = call("planetary_k_minute", hours=6,
                       limit=1)
        self.assertTrue(limited["more_named"])
        self.assertEqual(
            limited["samples"][-1]["kp_label"], "3M")

    def test_planetary_k_minute_caps(self):
        self.assertFalse(
            call("planetary_k_minute", hours=25)["ok"])
        self.assertFalse(
            call("planetary_k_minute", hours=0)["ok"])
        self.assertFalse(
            call("planetary_k_minute", hours=True)["ok"])

    def test_ask_parity_successor12(self):
        self.assertEqual(
            parse_ask(
                "differential proton flux last 24 hours"),
            {"action": "differential_proton_flux",
             "hours": 24, "query": "all"})
        self.assertEqual(
            parse_ask(
                "differential proton flux channel p2a "
                "last 6 hours"),
            {"action": "differential_proton_flux",
             "hours": 6, "query": "P2A"})
        self.assertEqual(
            parse_ask(
                "differential electron flux 865 kev "
                "last 12 hours"),
            {"action": "differential_electron_flux",
             "hours": 12, "query": "865"})
        self.assertEqual(
            parse_ask(
                "planetary k index minute last 6 hours"),
            {"action": "planetary_k_minute", "hours": 6})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("proton flux last 24 hours")["action"],
            "proton_flux")
        self.assertEqual(
            parse_ask("electron flux last 24 hours")["action"],
            "electron_flux")
        self.assertEqual(
            parse_ask("noaa scales")["action"], "noaa_scales")
        out = call("ask", text="planetary k index minute "
                               "last 6 hours")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor12_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("differential_proton_flux",
                     "differential_electron_flux",
                     "planetary_k_minute", "noaa_scales"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        out = call("status")
        for action in ("differential_proton_flux",
                       "differential_electron_flux",
                       "planetary_k_minute"):
            self.assertIn(action, out["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            out["caps"]["differential_hours"], "1..24")
        self.assertEqual(
            out["caps"]["k_minute_hours"], "1..24")
        self.assertIn(
            "P2A",
            out["caps"]["differential_proton_channels"])
        out = call("sources")
        for action in ("differential_proton_flux",
                       "differential_electron_flux",
                       "planetary_k_minute"):
            self.assertIn(action, out["sources"])
            self.assertNotIn(
                action, out["local_actions_no_network"])
        self.assertEqual(
            sorted(out["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com", "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        for output in ("space.differential_proton_flux",
                       "space.differential_electron_flux",
                       "space.planetary_k_minute"):
            self.assertIn(output, graph["outputs"])
        self.assertFalse(captured["needs_brain"])
        for action in ("differential_proton_flux",
                       "differential_electron_flux",
                       "planetary_k_minute"):
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
        self.assertIn("differential", captured["description"])
        self.assertIn("planetary K", captured["description"])


class SpaceObservatorySuccessor13Tests(unittest.TestCase):
    """xray flare latest, solar cycle observed/predicted.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from SWPC xray-flares-latest,
    observed-solar-cycle-indices and
    predicted-solar-cycle; injected evidence must read
    injected_fixture, never live. LL2 launch_windows
    re-probed through the organ the same day and still
    429 rate-limited, fixture-only, no UUID guessed.
    """

    def test_xray_flare_latest_derived_duration(self):
        out = call("xray_flare_latest")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["latest"]["max_class"], "B7.2")
        self.assertEqual(out["latest"]["satellite"], 18)
        self.assertEqual(
            out["latest"]["duration_minutes_derived"], 18.0)
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["latest"]["provenance"]["evidence"],
            "injected_fixture")

    def test_solar_cycle_observed_sentinel_null(self):
        out = call("solar_cycle_observed", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_months"], 3)
        self.assertEqual(out["count"], 2)
        self.assertTrue(out["more_named"])
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["sentinel_nulls"], 8)
        self.assertEqual(out["latest"]["month"], "2026-12")
        self.assertIsNone(out["latest"]["smoothed_ssn"])
        self.assertEqual(out["max_ssn_derived"], 96.7)
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["months"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_solar_cycle_predicted_spread(self):
        out = call("solar_cycle_predicted", limit=1)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_months"], 2)
        self.assertEqual(out["count"], 1)
        self.assertTrue(out["more_named"])
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertAlmostEqual(
            out["first"]["ssn_spread_derived"], 17.6)
        self.assertEqual(
            out["max_predicted_ssn_derived"], 90.0)
        self.assertIn("not an", out["note"])
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["months"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_solar_cycle_caps_guard(self):
        self.assertFalse(call(
            "solar_cycle_observed", limit=26)["ok"])
        self.assertFalse(call(
            "solar_cycle_predicted", limit=0)["ok"])
        self.assertFalse(call(
            "solar_cycle_observed", limit=True)["ok"])

    def test_ask_parity_successor13(self):
        self.assertEqual(parse_ask("latest xray flare"),
                         {"action": "xray_flare_latest"})
        self.assertEqual(
            parse_ask("solar cycle observed 6 months"),
            {"action": "solar_cycle_observed", "limit": 6})
        self.assertEqual(
            parse_ask("solar cycle predicted"),
            {"action": "solar_cycle_predicted",
             "limit": 12})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("solar flares last 24 hours")
            ["action"], "flare_activity")
        self.assertEqual(
            parse_ask("solar regions")["action"],
            "solar_regions")
        self.assertEqual(
            parse_ask("planetary k index minute last 6 "
                      "hours")["action"],
            "planetary_k_minute")
        out = call("ask", text="latest xray flare")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor13_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("xray_flare_latest",
                     "solar_cycle_observed",
                     "solar_cycle_predicted",
                     "planetary_k_minute"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("xray_flare_latest",
                       "solar_cycle_observed",
                       "solar_cycle_predicted"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"]["solar_cycle_page_cap"], 25)
        sources = call("sources")
        for action in ("xray_flare_latest",
                       "solar_cycle_observed",
                       "solar_cycle_predicted"):
            self.assertIn(action, sources["sources"])
            self.assertIn("services.swpc.noaa.gov",
                          sources["rungs"][action])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor25Tests(unittest.TestCase):
    """Secondary differential electron/proton + xray 6-hour.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from services.swpc.noaa.gov/json/
    goes/secondary/differential-electrons-6-hour.json,
    differential-protons-6-hour.json and
    xrays-6-hour.json; injected evidence must read
    injected_fixture, never live. Same tool, same
    hosts, no keys, census delta zero. RTSW wind/mag
    1m and NHATS exceed the sealed 1MB rung cap live
    and are not claimed; cap not raised. LL2
    launch_windows intermittent 429 debt named in
    the PR packet, no UUID guessed.
    """

    def test_diff_electron_secondary_6hour(self):
        out = call(
            "differential_electron_flux_secondary_6hour",
            limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_flux_derived"], 18728.955)
        self.assertEqual(out["energies_derived"],
                         ["129 keV", "1514 keV"])
        self.assertIn("secondary", out["note"])
        self.assertIn("not integral", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call(
            "differential_electron_flux_secondary_6hour",
            limit=3)
        self.assertIsNone(full["rows"][2]["flux"])
        self.assertIsNone(full["rows"][2]["satellite"])

    def test_diff_proton_secondary_6hour(self):
        out = call(
            "differential_proton_flux_secondary_6hour",
            limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_flux_derived"], 0.000893)
        self.assertEqual(out["channels_derived"],
                         ["P1", "P8C"])
        self.assertIn("secondary", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call(
            "differential_proton_flux_secondary_6hour",
            limit=3)
        self.assertIsNone(full["rows"][2]["flux"])
        self.assertIsNone(full["rows"][2]["yaw_flip"])
        self.assertIsNone(full["rows"][2]["channel"])

    def test_xray_secondary_6hour(self):
        out = call("xray_flux_secondary_6hour", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_flux_derived"], 4.174e-07)
        self.assertEqual(out["energies_derived"],
                         ["0.05-0.4nm", "0.1-0.8nm"])
        self.assertIn("not declared", out["note"])
        self.assertIn("secondary", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call("xray_flux_secondary_6hour", limit=3)
        self.assertIsNone(full["rows"][2]["flux"])
        self.assertIsNone(full["rows"][2]["observed_flux"])

    def test_successor25_caps_guard(self):
        self.assertFalse(call(
            "differential_electron_flux_secondary_6hour",
            limit=26)["ok"])
        self.assertFalse(call(
            "differential_proton_flux_secondary_6hour",
            limit=0)["ok"])
        self.assertFalse(call(
            "xray_flux_secondary_6hour", limit=True)["ok"])

    def test_ask_parity_successor25(self):
        self.assertEqual(
            parse_ask(
                "secondary differential electron flux "
                "6 hour 5 rows"),
            {"action":
             "differential_electron_flux_secondary_6hour",
             "limit": 5})
        self.assertEqual(
            parse_ask(
                "secondary differential proton flux "
                "6 hour"),
            {"action":
             "differential_proton_flux_secondary_6hour",
             "limit": 10})
        self.assertEqual(
            parse_ask("secondary xray flux 6 hour"),
            {"action": "xray_flux_secondary_6hour",
             "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask(
                "differential electron flux 6 hour"
            )["action"],
            "differential_electron_flux_6hour")
        self.assertEqual(
            parse_ask(
                "differential proton flux 6 hour"
            )["action"],
            "differential_proton_flux_6hour")
        self.assertEqual(
            parse_ask("xray flux 6 hour")["action"],
            "xray_flux_6hour")
        self.assertEqual(
            parse_ask("secondary electron flux 6 hour"
                      )["action"],
            "electron_flux_secondary_6hour")
        self.assertEqual(
            parse_ask("secondary xray flux")["action"],
            "xray_flux_secondary")
        out = call(
            "ask",
            text="secondary differential electron flux "
                 "6 hour")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor25_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in (
                "differential_electron_flux_secondary_6hour",
                "differential_proton_flux_secondary_6hour",
                "xray_flux_secondary_6hour",
                "magnetometer_secondary_6hour"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in (
                "differential_electron_flux_secondary_6hour",
                "differential_proton_flux_secondary_6hour",
                "xray_flux_secondary_6hour"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"][
                "xray_flux_secondary_6hour_page_cap"],
            25)
        sources = call("sources")
        for action in (
                "differential_electron_flux_secondary_6hour",
                "differential_proton_flux_secondary_6hour",
                "xray_flux_secondary_6hour"):
            self.assertIn(action, sources["sources"])
            self.assertIn("services.swpc.noaa.gov",
                          sources["rungs"][action])
            self.assertIn("secondary",
                          sources["rungs"][action])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor24Tests(unittest.TestCase):
    """Secondary electron/proton/magnetometer 6-hour.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from services.swpc.noaa.gov/json/
    goes/secondary/integral-electrons-6-hour.json,
    integral-protons-6-hour.json and
    magnetometers-6-hour.json; injected evidence
    must read injected_fixture, never live. Same
    tool, same hosts, no keys, census delta zero.
    RTSW wind/mag 1m and NHATS exceed the sealed
    1MB rung cap live and are not claimed; cap not
    raised. LL2 launch_windows intermittent 429
    debt named in the PR packet, no UUID guessed.
    """

    def test_electron_flux_secondary_6hour(self):
        out = call("electron_flux_secondary_6hour",
                   limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_flux_derived"], 2466.5)
        self.assertEqual(
            out["rows_ge_1000_pfu_derived"], 1)
        self.assertIn("not assessed", out["note"])
        self.assertIn("secondary", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call("electron_flux_secondary_6hour",
                    limit=3)
        self.assertIsNone(full["rows"][2]["flux"])
        self.assertIsNone(full["rows"][2]["satellite"])

    def test_proton_flux_secondary_6hour(self):
        out = call("proton_flux_secondary_6hour", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_flux_derived"], 12.5)
        self.assertEqual(out["energies_derived"],
                         [">=1 MeV", ">=10 MeV"])
        self.assertEqual(
            out["s1_threshold_rows_derived"], 1)
        self.assertIn("not declared", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call("proton_flux_secondary_6hour",
                    limit=3)
        self.assertIsNone(full["rows"][2]["flux"])

    def test_magnetometer_secondary_6hour(self):
        out = call("magnetometer_secondary_6hour",
                   limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_total_derived"], 100.0)
        self.assertEqual(out["arcjet_rows_derived"], 1)
        self.assertIn("secondary", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call("magnetometer_secondary_6hour",
                    limit=3)
        self.assertIsNone(full["rows"][2]["total"])
        self.assertIsNone(full["rows"][2]["arcjet_flag"])

    def test_successor24_caps_guard(self):
        self.assertFalse(call(
            "electron_flux_secondary_6hour",
            limit=26)["ok"])
        self.assertFalse(call(
            "proton_flux_secondary_6hour", limit=0)["ok"])
        self.assertFalse(call(
            "magnetometer_secondary_6hour",
            limit=True)["ok"])

    def test_ask_parity_successor24(self):
        self.assertEqual(
            parse_ask(
                "secondary electron flux 6 hour 5 rows"),
            {"action": "electron_flux_secondary_6hour",
             "limit": 5})
        self.assertEqual(
            parse_ask("secondary proton flux 6 hour"),
            {"action": "proton_flux_secondary_6hour",
             "limit": 10})
        self.assertEqual(
            parse_ask("secondary magnetometer 6 hour"),
            {"action": "magnetometer_secondary_6hour",
             "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("electron flux 6 hour")["action"],
            "electron_flux_6hour")
        self.assertEqual(
            parse_ask("proton flux 6 hour")["action"],
            "proton_flux_6hour")
        self.assertEqual(
            parse_ask("magnetometer 6 hour")["action"],
            "magnetometer_6hour")
        self.assertEqual(
            parse_ask("secondary electron flux")["action"],
            "electron_flux_secondary")
        self.assertEqual(
            parse_ask("secondary proton flux")["action"],
            "proton_flux_secondary")
        self.assertEqual(
            parse_ask("secondary magnetometer")["action"],
            "magnetometer_secondary")
        out = call(
            "ask", text="secondary electron flux 6 hour")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor24_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("electron_flux_secondary_6hour",
                     "proton_flux_secondary_6hour",
                     "magnetometer_secondary_6hour",
                     "differential_proton_flux_6hour"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("electron_flux_secondary_6hour",
                       "proton_flux_secondary_6hour",
                       "magnetometer_secondary_6hour"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"][
                "electron_flux_secondary_6hour_page_cap"],
            25)
        sources = call("sources")
        for action in ("electron_flux_secondary_6hour",
                       "proton_flux_secondary_6hour",
                       "magnetometer_secondary_6hour"):
            self.assertIn(action, sources["sources"])
            self.assertIn("services.swpc.noaa.gov",
                          sources["rungs"][action])
            self.assertIn("secondary",
                          sources["rungs"][action])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor23Tests(unittest.TestCase):
    """Electron/differential 6-hour GOES primary.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from services.swpc.noaa.gov/json/
    goes/primary/integral-electrons-6-hour.json,
    differential-electrons-6-hour.json and
    differential-protons-6-hour.json; injected
    evidence must read injected_fixture, never
    live. Same tool, same hosts, no keys, census
    delta zero. RTSW wind/mag 1m and NHATS exceed
    the sealed 1MB rung cap live and are not
    claimed; cap not raised. LL2 launch_windows
    intermittent 429 debt named in the PR packet,
    no UUID guessed.
    """

    def test_electron_flux_6hour(self):
        out = call("electron_flux_6hour", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_flux_derived"], 1777.6)
        self.assertEqual(
            out["rows_ge_1000_pfu_derived"], 1)
        self.assertIn("not assessed", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call("electron_flux_6hour", limit=3)
        self.assertIsNone(full["rows"][2]["flux"])
        self.assertIsNone(full["rows"][2]["satellite"])

    def test_differential_electron_flux_6hour(self):
        out = call("differential_electron_flux_6hour",
                   limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_flux_derived"], 15234.2)
        self.assertEqual(out["energies_derived"],
                         ["134 keV", "275 keV"])
        self.assertIn("not integral", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call("differential_electron_flux_6hour",
                    limit=3)
        self.assertIsNone(full["rows"][2]["flux"])

    def test_differential_proton_flux_6hour(self):
        out = call("differential_proton_flux_6hour",
                   limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_flux_derived"], 0.0024)
        self.assertEqual(out["channels_derived"],
                         ["P1", "P2"])
        self.assertIn("not integral", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call("differential_proton_flux_6hour",
                    limit=3)
        self.assertIsNone(full["rows"][2]["flux"])
        self.assertIsNone(full["rows"][2]["yaw_flip"])
        self.assertIsNone(full["rows"][2]["channel"])

    def test_successor23_caps_guard(self):
        self.assertFalse(call(
            "electron_flux_6hour", limit=26)["ok"])
        self.assertFalse(call(
            "differential_electron_flux_6hour",
            limit=0)["ok"])
        self.assertFalse(call(
            "differential_proton_flux_6hour",
            limit=True)["ok"])

    def test_ask_parity_successor23(self):
        self.assertEqual(
            parse_ask("electron flux 6 hour 5 rows"),
            {"action": "electron_flux_6hour", "limit": 5})
        self.assertEqual(
            parse_ask("differential electron flux 6 hour"),
            {"action": "differential_electron_flux_6hour",
             "limit": 10})
        self.assertEqual(
            parse_ask("differential proton flux 6 hour"),
            {"action": "differential_proton_flux_6hour",
             "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("xray flux 6 hour")["action"],
            "xray_flux_6hour")
        self.assertEqual(
            parse_ask("electron flux 3 day")["action"],
            "electron_flux_3day")
        self.assertEqual(
            parse_ask(
                "differential electron flux 3 day")["action"],
            "differential_electron_flux_3day")
        self.assertEqual(
            parse_ask(
                "secondary differential proton flux")["action"],
            "differential_proton_flux_secondary")
        out = call("ask", text="electron flux 6 hour")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor23_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("electron_flux_6hour",
                     "differential_electron_flux_6hour",
                     "differential_proton_flux_6hour",
                     "magnetometer_6hour"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("electron_flux_6hour",
                       "differential_electron_flux_6hour",
                       "differential_proton_flux_6hour"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"]["electron_flux_6hour_page_cap"],
            25)
        sources = call("sources")
        for action in ("electron_flux_6hour",
                       "differential_electron_flux_6hour",
                       "differential_proton_flux_6hour"):
            self.assertIn(action, sources["sources"])
            self.assertIn("services.swpc.noaa.gov",
                          sources["rungs"][action])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor22Tests(unittest.TestCase):
    """Xray/proton/magnetometer 6-hour GOES primary.

    Fixture shapes mirror the live payloads probed
    2026-12-26 through the organ fetch from
    services.swpc.noaa.gov/json/goes/primary/
    xrays-6-hour.json, integral-protons-6-hour.json
    and magnetometers-6-hour.json; injected
    evidence must read injected_fixture, never
    live. Same tool, same hosts, no keys, census
    delta zero. RTSW wind/mag 1m and NHATS exceed
    the sealed 1MB rung cap live and are not
    claimed; cap not raised. LL2 launch_windows
    intermittent 429 debt named in the PR packet,
    no UUID guessed.
    """

    def test_xray_flux_6hour(self):
        out = call("xray_flux_6hour", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_flux_derived"], 2.5e-07)
        self.assertEqual(out["energies_derived"],
                         ["0.05-0.4nm", "0.1-0.8nm"])
        self.assertIn("not declared", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call("xray_flux_6hour", limit=3)
        self.assertIsNone(full["rows"][2]["flux"])
        self.assertIsNone(full["rows"][2]["satellite"])

    def test_proton_flux_6hour(self):
        out = call("proton_flux_6hour", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_flux_derived"], 12.5)
        self.assertEqual(
            out["s1_threshold_rows_derived"], 1)
        self.assertIn("not declared", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call("proton_flux_6hour", limit=3)
        self.assertIsNone(full["rows"][2]["flux"])

    def test_magnetometer_6hour(self):
        out = call("magnetometer_6hour", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_total_derived"], 90.0)
        self.assertEqual(out["arcjet_rows_derived"], 1)
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call("magnetometer_6hour", limit=3)
        self.assertIsNone(full["rows"][2]["total"])
        self.assertIsNone(full["rows"][2]["arcjet_flag"])

    def test_successor22_caps_guard(self):
        self.assertFalse(call(
            "xray_flux_6hour", limit=26)["ok"])
        self.assertFalse(call(
            "proton_flux_6hour", limit=0)["ok"])
        self.assertFalse(call(
            "magnetometer_6hour", limit=True)["ok"])

    def test_ask_parity_successor22(self):
        self.assertEqual(
            parse_ask("xray flux 6 hour 5 rows"),
            {"action": "xray_flux_6hour", "limit": 5})
        self.assertEqual(
            parse_ask("proton flux 6 hour"),
            {"action": "proton_flux_6hour", "limit": 10})
        self.assertEqual(
            parse_ask("magnetometer 6 hour"),
            {"action": "magnetometer_6hour", "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("sunspot report")["action"],
            "sunspot_report")
        self.assertEqual(
            parse_ask("sentry impacts")["action"],
            "sentry_impacts")
        self.assertEqual(
            parse_ask("secondary xray flux")["action"],
            "xray_flux_secondary")
        self.assertEqual(
            parse_ask("proton flux 3 day")["action"],
            "proton_flux_3day")
        self.assertEqual(
            parse_ask("magnetometer 3 day")["action"],
            "magnetometer_3day")
        out = call("ask", text="xray flux 6 hour")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor22_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("xray_flux_6hour",
                     "proton_flux_6hour",
                     "magnetometer_6hour",
                     "sunspot_report"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("xray_flux_6hour",
                       "proton_flux_6hour",
                       "magnetometer_6hour"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"]["xray_flux_6hour_page_cap"], 25)
        sources = call("sources")
        for action in ("xray_flux_6hour",
                       "proton_flux_6hour",
                       "magnetometer_6hour"):
            self.assertIn(action, sources["sources"])
            self.assertIn("services.swpc.noaa.gov",
                          sources["rungs"][action])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor21Tests(unittest.TestCase):
    """Sentry impacts, Scout NEOCP, sunspot report.

    Fixture shapes mirror the live payloads probed
    2026-12-26 through the organ fetch from
    ssd-api.jpl.nasa.gov/sentry.api,
    ssd-api.jpl.nasa.gov/scout.api and
    services.swpc.noaa.gov/json/sunspot_report.json;
    injected evidence must read injected_fixture,
    never live. Same tool, same hosts, no keys,
    census delta zero. Primary/secondary GOES
    xrays-3-day and differential-protons-3-day
    exceed the sealed 1MB rung cap live and are
    not claimed; cap not raised. LL2
    launch_windows intermittent 429 debt named in
    the PR packet, no UUID guessed.
    """

    def test_sentry_impacts(self):
        out = call("sentry_impacts", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["rows"][0]["des"], "2026 XM12")
        self.assertEqual(out["max_ip_derived"],
                         0.000271777564)
        self.assertEqual(out["max_ps_cum_derived"], -5.17)
        self.assertIn("not a predicted", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call("sentry_impacts", limit=3)
        self.assertIsNone(full["rows"][2]["ip"])
        self.assertIsNone(full["rows"][2]["n_imp"])

    def test_scout_neocp(self):
        out = call("scout_neocp", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["rows"][0]["objectName"],
                         "v21dec6")
        self.assertIsNone(out["rows"][0]["rating"])
        self.assertIsNone(out["rows"][0]["caDist"])
        self.assertIsNone(out["rows"][0]["vInf"])
        self.assertEqual(out["max_neo_score_derived"], 100)
        self.assertEqual(out["max_pha_score_derived"], 23)
        self.assertIn("unconfirmed", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_sunspot_report(self):
        out = call("sunspot_report", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["latest"]["observatory"], "SVI")
        self.assertEqual(out["latest"]["region"], 4597)
        self.assertEqual(out["max_area_derived"], 40.0)
        self.assertEqual(out["regions_derived"],
                         [4581, 4597])
        self.assertEqual(out["observatories_derived"],
                         ["HOL", "SVI"])
        self.assertIn("not a", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")
        full = call("sunspot_report", limit=3)
        self.assertIsNone(full["rows"][1]["region"])
        self.assertIsNone(full["rows"][1]["area"])

    def test_successor21_caps_guard(self):
        self.assertFalse(call(
            "sentry_impacts", limit=26)["ok"])
        self.assertFalse(call(
            "scout_neocp", limit=0)["ok"])
        self.assertFalse(call(
            "sunspot_report", limit=True)["ok"])

    def test_ask_parity_successor21(self):
        self.assertEqual(
            parse_ask("sentry impacts 5 rows"),
            {"action": "sentry_impacts", "limit": 5})
        self.assertEqual(
            parse_ask("scout neocp"),
            {"action": "scout_neocp", "limit": 10})
        self.assertEqual(
            parse_ask("sunspot report"),
            {"action": "sunspot_report", "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("secondary xray flares 7 day")
            ["action"], "xray_flares_7day_secondary")
        self.assertEqual(
            parse_ask("solar regions")["action"],
            "solar_regions")
        self.assertEqual(
            parse_ask("asteroids near earth")["action"],
            "neo")
        out = call("ask", text="sentry impacts")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor21_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("sentry_impacts", "scout_neocp",
                     "sunspot_report",
                     "xray_flares_7day_secondary"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("sentry_impacts", "scout_neocp",
                       "sunspot_report"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"]["sentry_impacts_page_cap"], 25)
        sources = call("sources")
        for action in ("sentry_impacts", "scout_neocp",
                       "sunspot_report"):
            self.assertIn(action, sources["sources"])
        self.assertIn("ssd-api.jpl.nasa.gov",
                      sources["rungs"]["sentry_impacts"])
        self.assertIn("ssd-api.jpl.nasa.gov",
                      sources["rungs"]["scout_neocp"])
        self.assertIn("services.swpc.noaa.gov",
                      sources["rungs"]["sunspot_report"])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor20Tests(unittest.TestCase):
    """Secondary electron 3-day, secondary
    differential-electron 3-day, secondary xray
    flares 7-day.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from SWPC goes/secondary/
    integral-electrons-3-day,
    differential-electrons-3-day and
    xray-flares-7-day; injected evidence must read
    injected_fixture, never live. Same tool, same
    SWPC host, no keys, census delta zero.
    Secondary xrays-3-day and differential-
    protons-3-day exceed the sealed 1MB rung cap
    live and are not claimed; cap not raised. LL2
    launch_windows intermittent 429 debt named in
    the PR packet, no UUID guessed.
    """

    def test_electron_flux_secondary_3day(self):
        out = call("electron_flux_secondary_3day",
                   limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["flux"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertEqual(out["max_flux_derived"], 1234.5)
        self.assertIn(">=2 MeV",
                      out["energies_derived"])
        self.assertIn("cross-check", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_differential_electron_secondary_3day(self):
        out = call(
            "differential_electron_flux_secondary_3day",
            limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["flux"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertEqual(out["max_flux_derived"], 2500.5)
        self.assertIn("865 keV",
                      out["energies_derived"])
        self.assertIn("not integral", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_xray_flares_7day_secondary(self):
        out = call("xray_flares_7day_secondary",
                   limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_flares"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["satellite"])
        self.assertEqual(out["max_xrlong_derived"],
                         1.0e-06)
        self.assertEqual(
            out["by_max_class_letter_derived"],
            {"B": 1, "C": 1})
        self.assertEqual(
            out["flares"][0]["duration_minutes_derived"],
            24.0)
        self.assertIsNone(out["flares"][0]["max_ratio"])
        self.assertIn("cross-check", out["note"])
        self.assertEqual(
            out["flares"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_successor20_caps_guard(self):
        self.assertFalse(call(
            "electron_flux_secondary_3day",
            limit=26)["ok"])
        self.assertFalse(call(
            "differential_electron_flux_secondary_3day",
            limit=0)["ok"])
        self.assertFalse(call(
            "xray_flares_7day_secondary",
            limit=True)["ok"])

    def test_ask_parity_successor20(self):
        self.assertEqual(
            parse_ask("secondary electron flux "
                      "3 day 5 rows"),
            {"action": "electron_flux_secondary_3day",
             "limit": 5})
        self.assertEqual(
            parse_ask("secondary differential "
                      "electron flux 3 day"),
            {"action":
             "differential_electron_flux_secondary_3day",
             "limit": 10})
        self.assertEqual(
            parse_ask("secondary xray flares 7 day"),
            {"action": "xray_flares_7day_secondary",
             "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("secondary electron flux")
            ["action"], "electron_flux_secondary")
        self.assertEqual(
            parse_ask("electron flux 3 day")["action"],
            "electron_flux_3day")
        self.assertEqual(
            parse_ask("secondary differential "
                      "electron flux")["action"],
            "differential_electron_flux_secondary")
        self.assertEqual(
            parse_ask("differential electron flux "
                      "3 day")["action"],
            "differential_electron_flux_3day")
        self.assertEqual(
            parse_ask("xray flares 7 day")["action"],
            "xray_flares_7day")
        self.assertEqual(
            parse_ask("secondary xray flare latest")
            ["action"], "xray_flare_latest_secondary")
        self.assertEqual(
            parse_ask("secondary magnetometer 3 day")
            ["action"], "magnetometer_secondary_3day")
        out = call("ask",
                   text="secondary electron flux 3 day")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor20_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("electron_flux_secondary_3day",
                     "differential_electron_flux_secondary_3day",
                     "xray_flares_7day_secondary",
                     "differential_electron_flux_secondary"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("electron_flux_secondary_3day",
                       "differential_electron_flux_secondary_3day",
                       "xray_flares_7day_secondary"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"]
            ["electron_flux_secondary_3day_page_cap"],
            25)
        sources = call("sources")
        for action in ("electron_flux_secondary_3day",
                       "differential_electron_flux_secondary_3day",
                       "xray_flares_7day_secondary"):
            self.assertIn(action, sources["sources"])
            self.assertIn("services.swpc.noaa.gov",
                          sources["rungs"][action])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor19Tests(unittest.TestCase):
    """Secondary magnetometer 3-day, secondary
    proton 3-day, secondary differential-electron.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from SWPC goes/secondary/
    magnetometers-3-day, integral-protons-3-day
    and differential-electrons-1-day; injected
    evidence
    must read injected_fixture, never live. Same
    tool, same SWPC host, no keys, census delta
    zero. LL2 launch_windows intermittent 429 debt
    named in the PR packet, no UUID guessed.
    """

    def test_magnetometer_secondary_3day(self):
        out = call("magnetometer_secondary_3day",
                   limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["total"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertIsNone(out["latest"]["arcjet_flag"])
        self.assertEqual(out["max_total_derived"], 93.64)
        self.assertAlmostEqual(
            out["mean_total_derived"], 79.815)
        self.assertEqual(out["arcjet_rows_derived"], 1)
        self.assertIn("cross-check", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_proton_flux_secondary_3day(self):
        out = call("proton_flux_secondary_3day",
                   limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["flux"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertEqual(out["max_flux_derived"], 12.5)
        self.assertEqual(
            out["s1_threshold_rows_derived"], 1)
        self.assertIn(">=10 MeV",
                      out["energies_derived"])
        self.assertIn("not declared", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_differential_electron_flux_secondary(self):
        out = call("differential_electron_flux_secondary",
                   limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["flux"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertEqual(out["max_flux_derived"], 2500.5)
        self.assertIn("865 keV",
                      out["energies_derived"])
        self.assertIn("not integral", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_successor19_caps_guard(self):
        self.assertFalse(call(
            "magnetometer_secondary_3day", limit=26)["ok"])
        self.assertFalse(call(
            "proton_flux_secondary_3day",
            limit=0)["ok"])
        self.assertFalse(call(
            "differential_electron_flux_secondary",
            limit=True)["ok"])

    def test_ask_parity_successor19(self):
        self.assertEqual(
            parse_ask("secondary magnetometer "
                      "3 day 5 rows"),
            {"action": "magnetometer_secondary_3day",
             "limit": 5})
        self.assertEqual(
            parse_ask("secondary proton flux 3 day"),
            {"action": "proton_flux_secondary_3day",
             "limit": 10})
        self.assertEqual(
            parse_ask("secondary differential "
                      "electron flux"),
            {"action":
             "differential_electron_flux_secondary",
             "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("secondary xray flux")["action"],
            "xray_flux_secondary")
        self.assertEqual(
            parse_ask("secondary magnetometer")
            ["action"], "magnetometer_secondary")
        self.assertEqual(
            parse_ask("secondary proton flux")
            ["action"], "proton_flux_secondary")
        self.assertEqual(
            parse_ask("magnetometer 3 day")["action"],
            "magnetometer_3day")
        self.assertEqual(
            parse_ask("secondary differential "
                      "proton flux")["action"],
            "differential_proton_flux_secondary")
        self.assertEqual(
            parse_ask("differential electron flux "
                      "3 day")["action"],
            "differential_electron_flux_3day")
        self.assertEqual(
            parse_ask("differential proton flux "
                      "last 24 hours")["action"],
            "differential_proton_flux")
        self.assertEqual(
            parse_ask("differential electron flux "
                      "last 24 hours")["action"],
            "differential_electron_flux")
        self.assertEqual(
            parse_ask("proton flux 3 day")["action"],
            "proton_flux_3day")
        out = call("ask",
                   text="secondary magnetometer 3 day")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor19_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("magnetometer_secondary_3day",
                     "proton_flux_secondary_3day",
                     "differential_electron_flux_secondary",
                     "differential_proton_flux_secondary"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("magnetometer_secondary_3day",
                       "proton_flux_secondary_3day",
                       "differential_electron_flux_secondary"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"]
            ["magnetometer_secondary_3day_page_cap"],
            25)
        sources = call("sources")
        for action in ("magnetometer_secondary_3day",
                       "proton_flux_secondary_3day",
                       "differential_electron_flux_secondary"):
            self.assertIn(action, sources["sources"])
            self.assertIn("services.swpc.noaa.gov",
                          sources["rungs"][action])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor18Tests(unittest.TestCase):
    """Differential-electron 3-day, magnetometer 3-day,
    secondary differential-proton.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from SWPC goes/primary/differential-electrons-3-day,
    magnetometers-3-day and goes/secondary/
    differential-protons-1-day; injected evidence must read
    injected_fixture, never live. Same tool, same
    SWPC host, no keys, census delta zero. LL2
    launch_windows intermittent 429 debt named in
    the PR packet, no UUID guessed.
    """

    def test_differential_electron_flux_3day(self):
        out = call("differential_electron_flux_3day",
                   limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["flux"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertEqual(out["max_flux_derived"], 2500.5)
        self.assertIn("275 keV",
                      out["energies_derived"])
        self.assertIn("not integral", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_magnetometer_3day_primary(self):
        out = call("magnetometer_3day", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["total"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertIsNone(out["latest"]["arcjet_flag"])
        self.assertEqual(out["max_total_derived"], 93.64)
        self.assertAlmostEqual(
            out["mean_total_derived"], 87.07)
        self.assertEqual(out["arcjet_rows_derived"], 1)
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_differential_proton_flux_secondary(self):
        out = call("differential_proton_flux_secondary",
                   limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["flux"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertIsNone(out["latest"]["yaw_flip"])
        self.assertEqual(out["max_flux_derived"], 12.5)
        self.assertIn("P2A", out["channels_derived"])
        self.assertIn("not integral", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_successor18_caps_guard(self):
        self.assertFalse(call(
            "differential_electron_flux_3day",
            limit=26)["ok"])
        self.assertFalse(call(
            "magnetometer_3day", limit=0)["ok"])
        self.assertFalse(call(
            "differential_proton_flux_secondary",
            limit=True)["ok"])

    def test_ask_parity_successor18(self):
        self.assertEqual(
            parse_ask("differential electron flux "
                      "3 day 5 rows"),
            {"action": "differential_electron_flux_3day",
             "limit": 5})
        self.assertEqual(
            parse_ask("magnetometer 3 day"),
            {"action": "magnetometer_3day",
             "limit": 10})
        self.assertEqual(
            parse_ask("secondary differential "
                      "proton flux"),
            {"action":
             "differential_proton_flux_secondary",
             "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("secondary xray flux")["action"],
            "xray_flux_secondary")
        self.assertEqual(
            parse_ask("secondary magnetometer")
            ["action"], "magnetometer_secondary")
        self.assertEqual(
            parse_ask("differential proton flux "
                      "last 24 hours")["action"],
            "differential_proton_flux")
        self.assertEqual(
            parse_ask("proton flux 3 day")["action"],
            "proton_flux_3day")
        self.assertEqual(
            parse_ask("goes magnetometer last 24 hours")
            ["action"], "goes_magnetometer")
        out = call("ask", text="magnetometer 3 day")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor18_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("differential_electron_flux_3day",
                     "magnetometer_3day",
                     "differential_proton_flux_secondary",
                     "xray_flux_secondary"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("differential_electron_flux_3day",
                       "magnetometer_3day",
                       "differential_proton_flux_secondary"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"]["magnetometer_3day_page_cap"],
            25)
        sources = call("sources")
        for action in ("differential_electron_flux_3day",
                       "magnetometer_3day",
                       "differential_proton_flux_secondary"):
            self.assertIn(action, sources["sources"])
            self.assertIn("services.swpc.noaa.gov",
                          sources["rungs"][action])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor17Tests(unittest.TestCase):
    """Secondary proton/magnetometer/xray flux.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from SWPC goes/secondary/
    integral-protons-1-day, magnetometers-1-day and
    xrays-1-day; injected evidence must read
    injected_fixture, never live. Same tool, same
    SWPC host, no keys, census delta zero. LL2
    launch_windows intermittent 429 debt named in
    the PR packet, no UUID guessed.
    """

    def test_proton_flux_secondary_cross_check(self):
        out = call("proton_flux_secondary", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["count"], 2)
        self.assertTrue(out["more_named"])
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["flux"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertEqual(out["max_flux_derived"], 12.5)
        self.assertEqual(
            out["s1_threshold_rows_derived"], 1)
        self.assertIn(">=10 MeV",
                      out["energies_derived"])
        self.assertIn("cross-check", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_magnetometer_secondary_cross_check(self):
        out = call("magnetometer_secondary", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["total"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertIsNone(out["latest"]["arcjet_flag"])
        self.assertEqual(out["max_total_derived"], 80.5)
        self.assertAlmostEqual(
            out["mean_total_derived"], 73.245)
        self.assertEqual(out["arcjet_rows_derived"], 1)
        self.assertIn("cross-check", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_xray_flux_secondary_cross_check(self):
        out = call("xray_flux_secondary", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["flux"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertEqual(out["max_flux_derived"], 2.5e-6)
        self.assertIn("0.1-0.8nm",
                      out["energies_derived"])
        self.assertIn("cross-check", out["note"])
        self.assertIn("not declared", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_successor17_caps_guard(self):
        self.assertFalse(call(
            "proton_flux_secondary", limit=26)["ok"])
        self.assertFalse(call(
            "magnetometer_secondary", limit=0)["ok"])
        self.assertFalse(call(
            "xray_flux_secondary", limit=True)["ok"])

    def test_ask_parity_successor17(self):
        self.assertEqual(
            parse_ask("secondary proton flux 5 rows"),
            {"action": "proton_flux_secondary",
             "limit": 5})
        self.assertEqual(
            parse_ask("secondary magnetometer"),
            {"action": "magnetometer_secondary",
             "limit": 10})
        self.assertEqual(
            parse_ask("secondary xray flux"),
            {"action": "xray_flux_secondary",
             "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("proton flux last 24 hours")
            ["action"], "proton_flux")
        self.assertEqual(
            parse_ask("proton flux 3 day")["action"],
            "proton_flux_3day")
        self.assertEqual(
            parse_ask("goes magnetometer last 24 hours")
            ["action"], "goes_magnetometer")
        self.assertEqual(
            parse_ask("secondary electron flux")
            ["action"], "electron_flux_secondary")
        self.assertEqual(
            parse_ask("secondary xray flare latest")
            ["action"], "xray_flare_latest_secondary")
        out = call("ask", text="secondary proton flux")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor17_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("proton_flux_secondary",
                     "magnetometer_secondary",
                     "xray_flux_secondary",
                     "electron_flux_secondary"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("proton_flux_secondary",
                       "magnetometer_secondary",
                       "xray_flux_secondary"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"][
                "magnetometer_secondary_page_cap"], 25)
        sources = call("sources")
        for action in ("proton_flux_secondary",
                       "magnetometer_secondary",
                       "xray_flux_secondary"):
            self.assertIn(action, sources["sources"])
            self.assertIn("services.swpc.noaa.gov",
                          sources["rungs"][action])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor16Tests(unittest.TestCase):
    """Proton 3day, Boulder K minute, secondary electrons.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from SWPC goes/primary/
    integral-protons-3-day, boulder_k_index_1m and
    goes/secondary/integral-electrons-1-day; injected
    evidence must read injected_fixture, never live.
    The GOES primary xrays-3-day product was probed
    and rejected for this slice: its payload exceeds
    the organ 1MB rung cap, so no action claims it.
    LL2 launch_windows intermittent 429 debt named
    in the PR packet, no UUID guessed.
    """

    def test_proton_flux_3day_derived(self):
        out = call("proton_flux_3day", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["count"], 2)
        self.assertTrue(out["more_named"])
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["flux"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertEqual(out["max_flux_derived"], 12.5)
        self.assertEqual(
            out["s1_threshold_rows_derived"], 1)
        self.assertIn(">=10 MeV",
                      out["energies_derived"])
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_boulder_k_minute_local_not_planetary(self):
        out = call("boulder_k_minute", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["k_index"])
        self.assertEqual(out["max_k_index_derived"], 5.5)
        self.assertAlmostEqual(
            out["mean_k_index_derived"], 4.7)
        self.assertEqual(out["rows_ge_5_derived"], 1)
        self.assertIn("not planetary Kp", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_electron_flux_secondary_cross_check(self):
        out = call("electron_flux_secondary", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["flux"])
        self.assertIsNone(out["latest"]["satellite"])
        self.assertEqual(out["max_flux_derived"], 7071.34)
        self.assertEqual(
            out["rows_ge_1000_pfu_derived"], 1)
        self.assertIn("cross-check", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_successor16_caps_guard(self):
        self.assertFalse(call(
            "proton_flux_3day", limit=26)["ok"])
        self.assertFalse(call(
            "boulder_k_minute", limit=0)["ok"])
        self.assertFalse(call(
            "electron_flux_secondary", limit=True)["ok"])

    def test_ask_parity_successor16(self):
        self.assertEqual(
            parse_ask("proton flux 3 day 5 rows"),
            {"action": "proton_flux_3day", "limit": 5})
        self.assertEqual(
            parse_ask("boulder k index minute"),
            {"action": "boulder_k_minute", "limit": 10})
        self.assertEqual(
            parse_ask("secondary electron flux"),
            {"action": "electron_flux_secondary",
             "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("proton flux last 24 hours")
            ["action"], "proton_flux")
        self.assertEqual(
            parse_ask("planetary k index minute "
                      "last 6 hours")["action"],
            "planetary_k_minute")
        self.assertEqual(
            parse_ask("electron flux last 24 hours")
            ["action"], "electron_flux")
        self.assertEqual(
            parse_ask("electron flux 3 day")["action"],
            "electron_flux_3day")
        out = call("ask", text="boulder k index minute")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor16_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("proton_flux_3day",
                     "boulder_k_minute",
                     "electron_flux_secondary",
                     "solar_flux_10cm"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("proton_flux_3day",
                       "boulder_k_minute",
                       "electron_flux_secondary"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"]["boulder_k_minute_page_cap"],
            25)
        sources = call("sources")
        for action in ("proton_flux_3day",
                       "boulder_k_minute",
                       "electron_flux_secondary"):
            self.assertIn(action, sources["sources"])
            self.assertIn("services.swpc.noaa.gov",
                          sources["rungs"][action])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor15Tests(unittest.TestCase):
    """Secondary flare latest, electron 3day, 10cm flux.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from SWPC goes/secondary/
    xray-flares-latest, goes/primary/
    integral-electrons-3-day and
    products/summary/10cm-flux; injected evidence must
    read injected_fixture, never live. RTSW 1-minute
    products were probed and rejected for this slice:
    their payloads exceed the organ 1MB rung cap, so
    no action claims them. LL2 launch_windows
    intermittent 429 debt named in the PR packet, no
    UUID guessed.
    """

    def test_secondary_flare_latest_nulls(self):
        out = call("xray_flare_latest_secondary", limit=5)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 1)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["latest"]["satellite"], 19)
        self.assertEqual(out["latest"]["max_class"], "B6.4")
        self.assertIsNone(out["latest"]["current_ratio"])
        self.assertEqual(
            out["latest"]["duration_minutes_derived"],
            19.0)
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["flares"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_electron_flux_3day_derived(self):
        out = call("electron_flux_3day", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["count"], 2)
        self.assertTrue(out["more_named"])
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertIsNone(out["latest"]["flux"])
        self.assertIsNone(out["rows"][0]["satellite"])
        self.assertEqual(out["max_flux_derived"], 1964.62)
        self.assertEqual(
            out["rows_ge_1000_pfu_derived"], 1)
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_solar_flux_10cm_summary(self):
        out = call("solar_flux_10cm", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["latest"]["flux"], 96)
        self.assertIsNone(out["rows"][1]["flux"])
        self.assertIn("not", out["note"])
        self.assertEqual(
            out["latest"]["provenance"]["evidence"],
            "injected_fixture")

    def test_successor15_caps_guard(self):
        self.assertFalse(call(
            "xray_flare_latest_secondary", limit=26)["ok"])
        self.assertFalse(call(
            "electron_flux_3day", limit=0)["ok"])
        self.assertFalse(call(
            "solar_flux_10cm", limit=True)["ok"])

    def test_ask_parity_successor15(self):
        self.assertEqual(
            parse_ask("secondary xray flare latest"),
            {"action": "xray_flare_latest_secondary",
             "limit": 5})
        self.assertEqual(
            parse_ask("electron flux 3 day 5 rows"),
            {"action": "electron_flux_3day", "limit": 5})
        self.assertEqual(
            parse_ask("10cm flux summary"),
            {"action": "solar_flux_10cm", "limit": 5})
        # Predecessor routes unshadowed.
        self.assertEqual(parse_ask("latest xray flare"),
                         {"action": "xray_flare_latest"})
        self.assertEqual(
            parse_ask("electron flux last 24 hours")
            ["action"], "electron_flux")
        self.assertEqual(
            parse_ask("solar radio flux last 30 days")
            ["action"], "solar_radio_flux")
        out = call("ask", text="electron flux 3 day")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor15_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("xray_flare_latest_secondary",
                     "electron_flux_3day",
                     "solar_flux_10cm",
                     "solar_probabilities"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("xray_flare_latest_secondary",
                       "electron_flux_3day",
                       "solar_flux_10cm"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"]["electron_flux_3day_page_cap"],
            25)
        sources = call("sources")
        for action in ("xray_flare_latest_secondary",
                       "electron_flux_3day",
                       "solar_flux_10cm"):
            self.assertIn(action, sources["sources"])
            self.assertIn("services.swpc.noaa.gov",
                          sources["rungs"][action])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor14Tests(unittest.TestCase):
    """Aurora OVATION, xray flares 7-day, solar probs.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from SWPC ovation_aurora_latest,
    goes/primary/xray-flares-7-day and
    solar_probabilities; injected evidence must read
    injected_fixture, never live. LL2 launch_windows
    re-probed through the organ the same day; result
    named in the PR packet, no UUID guessed.
    """

    def test_aurora_ovation_top_cells_derived(self):
        out = call("aurora_ovation", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["grid_cells"], 4)
        self.assertEqual(out["count"], 2)
        self.assertTrue(out["more_named"])
        self.assertEqual(out["skipped_malformed_rows"], 2)
        self.assertEqual(out["max_probability_derived"], 55)
        self.assertEqual(out["cells_ge_10_derived"], 3)
        self.assertEqual(out["cells_ge_50_derived"], 1)
        self.assertEqual(
            out["top_cells"][0]["aurora_probability"], 55)
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["top_cells"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_xray_flares_7day_derived_counts(self):
        out = call("xray_flares_7day", limit=1)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_flares"], 2)
        self.assertEqual(out["count"], 1)
        self.assertTrue(out["more_named"])
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["latest"]["max_class"], "C1.0")
        self.assertIsNone(out["latest"]["satellite"])
        self.assertEqual(
            out["latest"]["duration_minutes_derived"], 18.0)
        self.assertEqual(
            out["by_max_class_letter_derived"],
            {"B": 1, "C": 1})
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["flares"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_solar_probabilities_latest_max(self):
        out = call("solar_probabilities", limit=1)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_days"], 2)
        self.assertEqual(out["count"], 1)
        self.assertTrue(out["more_named"])
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["latest"]["date"],
                         "2026-12-25T00:00:00")
        self.assertEqual(out["latest"]["c_class_1_day"], 25)
        self.assertEqual(
            out["latest"]["polar_cap_absorption"], "green")
        self.assertEqual(
            out["max_c_class_1_day_derived"], 45)
        self.assertIn("not an", out["note"])
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["days"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_successor14_caps_guard(self):
        self.assertFalse(call(
            "aurora_ovation", limit=26)["ok"])
        self.assertFalse(call(
            "xray_flares_7day", limit=0)["ok"])
        self.assertFalse(call(
            "solar_probabilities", limit=True)["ok"])

    def test_ask_parity_successor14(self):
        self.assertEqual(
            parse_ask("aurora ovation 5 cells"),
            {"action": "aurora_ovation", "limit": 5})
        self.assertEqual(
            parse_ask("xray flares 7 day"),
            {"action": "xray_flares_7day", "limit": 10})
        self.assertEqual(
            parse_ask("solar probabilities 3 days"),
            {"action": "solar_probabilities", "limit": 3})
        # Predecessor routes unshadowed.
        self.assertEqual(parse_ask("latest xray flare"),
                         {"action": "xray_flare_latest"})
        self.assertEqual(
            parse_ask("solar cycle observed")
            ["action"], "solar_cycle_observed")
        self.assertEqual(
            parse_ask("solar flares last 24 hours")
            ["action"], "flare_activity")
        out = call("ask", text="solar probabilities")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor14_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("aurora_ovation", "xray_flares_7day",
                     "solar_probabilities",
                     "xray_flare_latest"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("aurora_ovation",
                       "xray_flares_7day",
                       "solar_probabilities"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(
            status["caps"]["ovation_page_cap"], 25)
        sources = call("sources")
        for action in ("aurora_ovation",
                       "xray_flares_7day",
                       "solar_probabilities"):
            self.assertIn(action, sources["sources"])
            self.assertIn("services.swpc.noaa.gov",
                          sources["rungs"][action])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor26Tests(unittest.TestCase):
    """RTSW ephemerides + tracked list + coordinates.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from services.swpc.noaa.gov/json/rtsw/
    rtsw_ephemerides_1h.json,
    api.wheretheiss.at/v1/satellites and
    /v1/coordinates/6.45,3.39; injected evidence must
    read injected_fixture, never live. Same tool, same
    hosts, no keys, census delta zero. GOES 3-day
    differential-proton/xray (primary+secondary),
    differential-electron 7-day, RTSW and NHATS exceed
    the sealed 1MB rung cap live and are not claimed;
    cap not raised. LL2 launch_windows intermittent
    429 debt named in the PR packet, no UUID guessed.
    """

    def test_rtsw_ephemerides(self):
        out = call("rtsw_ephemerides", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["active_rows_derived"], 1)
        self.assertEqual(out["sources_derived"],
                         ["ACE", "DSCOVR"])
        row = out["rows"][0]
        self.assertEqual(row["source"], "ACE")
        self.assertIsNone(row["vx_gci_km_s"])
        self.assertEqual(row["x_gse_km"], 1543476.0)
        self.assertIsNone(out["rows"][1]["cadence_s"])
        self.assertIn("not solar-wind", out["note"])
        self.assertEqual(
            row["provenance"]["evidence"],
            "injected_fixture")

    def test_tracked_satellites(self):
        out = call("tracked_satellites", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["norad_ids_derived"], [25544])
        self.assertIsNone(out["rows"][1]["norad_id"])
        self.assertIn("not the full", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_coordinates_lookup(self):
        out = call("coordinates_lookup", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 1)
        self.assertEqual(out["hemisphere_derived"],
                         "north")
        row = out["rows"][0]
        self.assertEqual(row["timezone_id"],
                         "Africa/Lagos")
        self.assertEqual(row["country_code"], "NG")
        self.assertEqual(row["utc_offset_hours"], 1.0)
        self.assertIn("not an observing", out["note"])
        self.assertEqual(
            row["provenance"]["evidence"],
            "injected_fixture")

    def test_successor26_caps_guard(self):
        self.assertFalse(call(
            "rtsw_ephemerides", limit=26)["ok"])
        self.assertFalse(call(
            "rtsw_ephemerides", limit=True)["ok"])
        self.assertFalse(call(
            "tracked_satellites", limit=26)["ok"])
        self.assertFalse(call(
            "coordinates_lookup")["ok"])
        self.assertFalse(call(
            "coordinates_lookup", latitude=91,
            longitude=0)["ok"])

    def test_ask_parity_successor26(self):
        self.assertEqual(
            parse_ask("rtsw ephemerides 5 rows"),
            {"action": "rtsw_ephemerides",
             "limit": 5})
        self.assertEqual(
            parse_ask("tracked satellites"),
            {"action": "tracked_satellites",
             "limit": 10})
        self.assertEqual(
            parse_ask("coordinates lookup 6.45, 3.39"),
            {"action": "coordinates_lookup",
             "latitude": 6.45, "longitude": 3.39})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("satellite 25544")["action"],
            "satellite")
        self.assertEqual(
            parse_ask("satellite search goes")["action"],
            "satellite_search")
        self.assertEqual(
            parse_ask(
                "secondary xray flux 6 hour")["action"],
            "xray_flux_secondary_6hour")
        out = call("ask", text="tracked satellites")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor26_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("rtsw_ephemerides",
                     "tracked_satellites",
                     "coordinates_lookup",
                     "xray_flux_secondary_6hour"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("rtsw_ephemerides",
                       "tracked_satellites",
                       "coordinates_lookup"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
            self.assertIn(action + "_page_cap",
                          status["caps"])
        sources = call("sources")
        for action in ("rtsw_ephemerides",
                       "tracked_satellites",
                       "coordinates_lookup"):
            self.assertIn(action, sources["sources"])
            self.assertIn(action, sources["rungs"])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        for action in ("rtsw_ephemerides",
                       "tracked_satellites",
                       "coordinates_lookup"):
            self.assertIn("space." + action,
                          graph["outputs"])
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
            self.assertIn(action,
                          captured["parameters"]["action"])


class SpaceObservatorySuccessor27Tests(unittest.TestCase):
    """SATCAT entry + edited events + SBDB query.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from celestrak.org/satcat/records.php,
    services.swpc.noaa.gov/json/edited_events.json and
    ssd-api.jpl.nasa.gov/sbdb_query.api; injected
    evidence must read injected_fixture, never live.
    Same tool, same hosts, no keys, census delta zero.
    GOES xray 3-day exceeds the sealed 1MB rung cap
    live and is not claimed; cap not raised. LL2
    launch_windows intermittent 429 debt named in
    the PR packet, no UUID guessed.
    """

    def test_satellite_catalog_entry(self):
        out = call("satellite_catalog_entry",
                   norad_id=25544)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 1)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        row = out["rows"][0]
        self.assertEqual(row["object_name"], "ISS (ZARYA)")
        self.assertEqual(row["norad_id"], 25544)
        self.assertIsNone(row["decay_date"])
        self.assertFalse(row["decayed_derived"])
        self.assertEqual(row["period_min"], 92.9)
        self.assertIn("not a live position", out["note"])
        self.assertEqual(
            row["provenance"]["evidence"],
            "injected_fixture")

    def test_solar_edited_events(self):
        out = call("solar_edited_events", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["type_counts_derived"],
                         {"XRA": 2})
        self.assertIsNone(out["rows"][0]["location"])
        self.assertIsNone(out["rows"][1]["coded_type"])
        self.assertIn("not a flare forecast",
                      out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_small_body_query(self):
        out = call("small_body_query", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 1608244)
        self.assertEqual(out["count"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["class_counts_derived"],
                         {"MBA": 2})
        self.assertEqual(out["rows"][0]["full_name"],
                         "1 Ceres (A801 AA)")
        self.assertIn("not a close-approach", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_successor27_caps_guard(self):
        self.assertFalse(call(
            "satellite_catalog_entry")["ok"])
        self.assertFalse(call(
            "satellite_catalog_entry",
            norad_id=True)["ok"])
        self.assertFalse(call(
            "satellite_catalog_entry",
            norad_id=1000000)["ok"])
        self.assertFalse(call(
            "solar_edited_events", limit=26)["ok"])
        self.assertFalse(call(
            "small_body_query", limit=True)["ok"])

    def test_ask_parity_successor27(self):
        self.assertEqual(
            parse_ask("satellite catalog entry 25544"),
            {"action": "satellite_catalog_entry",
             "norad_id": 25544})
        self.assertEqual(
            parse_ask("solar edited events 5 rows"),
            {"action": "solar_edited_events",
             "limit": 5})
        self.assertEqual(
            parse_ask("small body query"),
            {"action": "small_body_query", "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("satellite 25544")["action"],
            "satellite")
        self.assertEqual(
            parse_ask("satellite search goes")["action"],
            "satellite_search")
        self.assertEqual(
            parse_ask("rtsw ephemerides")["action"],
            "rtsw_ephemerides")
        self.assertEqual(
            parse_ask("tracked satellites")["action"],
            "tracked_satellites")
        out = call("ask", text="solar edited events")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor27_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("satellite_catalog_entry",
                     "solar_edited_events",
                     "small_body_query",
                     "rtsw_ephemerides",
                     "coordinates_lookup"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("satellite_catalog_entry",
                       "solar_edited_events",
                       "small_body_query"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
            self.assertIn(action + "_page_cap",
                          status["caps"])
        sources = call("sources")
        for action in ("satellite_catalog_entry",
                       "solar_edited_events",
                       "small_body_query"):
            self.assertIn(action, sources["sources"])
            self.assertIn(action, sources["rungs"])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        for action in ("satellite_catalog_entry",
                       "solar_edited_events",
                       "small_body_query"):
            self.assertIn("space." + action,
                          graph["outputs"])
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
            self.assertIn(action,
                          captured["parameters"]["action"])


class SpaceObservatorySuccessor28Tests(unittest.TestCase):
    """Positions + SATCAT group + stellar hosts.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from api.wheretheiss.at positions,
    celestrak.org/satcat/records.php GROUP=stations
    and exoplanetarchive stellarhosts TAP; injected
    evidence must read injected_fixture, never live.
    Same tool, same hosts, no keys, census delta
    zero. GOES xray 3-day and RTSW wind 1m exceed
    the sealed 1MB rung cap live and are not
    claimed; cap not raised. LL2 launch_windows
    and event upcoming returned HTTP 429 on probe;
    intermittent debt named, no UUID guessed.
    """

    def test_satellite_positions(self):
        out = call("satellite_positions", norad_id=25544)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(
            out["altitude_change_km_derived"], 7.52)
        self.assertIsNone(out["rows"][1]["visibility"])
        self.assertIn("not a pass prediction",
                      out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_satellite_catalog_group(self):
        out = call("satellite_catalog_group",
                   query="stations", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["decayed_count_derived"], 1)
        self.assertEqual(out["owner_counts_derived"],
                         {"ISS": 2})
        self.assertIsNone(out["rows"][0]["decay_date"])
        self.assertFalse(out["rows"][0]["decayed_derived"])
        self.assertIn("not live positions", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_stellar_hosts(self):
        out = call("stellar_hosts", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["nearest_derived"],
                         "HD 115404 A")
        self.assertIsNone(
            out["rows"][0]["effective_temperature_k"])
        self.assertEqual(
            out["rows"][0]["distance_ly_derived"], 35.82)
        self.assertIn("not a planet census", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_successor28_caps_guard(self):
        self.assertFalse(call(
            "satellite_positions")["ok"])
        self.assertFalse(call(
            "satellite_positions", norad_id=True)["ok"])
        self.assertFalse(call(
            "satellite_positions",
            norad_id=1000000)["ok"])
        self.assertFalse(call(
            "satellite_catalog_group",
            query="active")["ok"])
        self.assertFalse(call(
            "stellar_hosts", limit=26)["ok"])
        self.assertFalse(call(
            "stellar_hosts", limit=True)["ok"])

    def test_ask_parity_successor28(self):
        self.assertEqual(
            parse_ask("satellite positions 25544"),
            {"action": "satellite_positions",
             "norad_id": 25544})
        self.assertEqual(
            parse_ask("satellite catalog group stations"),
            {"action": "satellite_catalog_group",
             "query": "stations", "limit": 10})
        self.assertEqual(
            parse_ask("stellar hosts 5 rows"),
            {"action": "stellar_hosts", "limit": 5})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("satellite catalog entry 25544")
            ["action"], "satellite_catalog_entry")
        self.assertEqual(
            parse_ask("satellite group stations")
            ["action"], "satellite_group")
        self.assertEqual(
            parse_ask("satellite 25544")["action"],
            "satellite")
        self.assertEqual(
            parse_ask("small body query")["action"],
            "small_body_query")
        out = call("ask", text="stellar hosts")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor28_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("satellite_positions",
                     "satellite_catalog_group",
                     "stellar_hosts",
                     "satellite_catalog_entry",
                     "small_body_query"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("satellite_positions",
                       "satellite_catalog_group",
                       "stellar_hosts"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
            self.assertIn(action + "_page_cap",
                          status["caps"])
        sources = call("sources")
        for action in ("satellite_positions",
                       "satellite_catalog_group",
                       "stellar_hosts"):
            self.assertIn(action, sources["sources"])
            self.assertIn(action, sources["rungs"])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        for action in ("satellite_positions",
                       "satellite_catalog_group",
                       "stellar_hosts"):
            self.assertIn("space." + action,
                          graph["outputs"])
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
            self.assertIn(action,
                          captured["parameters"]["action"])


class SpaceObservatorySuccessor29Tests(unittest.TestCase):
    """X-ray 1-day + nearest planets + SBDB class.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from SWPC GOES primary xrays-1-day,
    exoplanetarchive pscomppars sy_dist<10 and
    ssd-api sbdb_query sb-class=APO; injected
    evidence must read injected_fixture, never live.
    Same tool, same hosts, no keys, census delta
    zero. GOES xray 3-day exceeds the sealed 1MB
    rung cap live and is not claimed; cap not
    raised. LL2 event upcoming returned HTTP 429
    on probe; intermittent debt named, no UUID
    guessed. TAP top-N ordering is not trusted:
    nearest planets are sorted by distance here.
    """

    def test_xray_flux_1day(self):
        out = call("xray_flux_1day", limit=3)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 5)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_flux_derived"], 1.5e-5)
        self.assertEqual(out["energies_derived"],
                         ["0.05-0.4nm", "0.1-0.8nm"])
        self.assertIsNone(out["rows"][0]["observed_flux"])
        self.assertIn("not declared here", out["note"])
        self.assertIn("1MB rung", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_nearest_planets(self):
        out = call("nearest_planets", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["nearest_derived"],
                         "Proxima Cen b")
        self.assertEqual(out["rows"][0]["planet_name"],
                         "Proxima Cen b")
        self.assertIsNone(out["rows"][0]["radius_earth"])
        self.assertEqual(
            out["rows"][0]["distance_ly_derived"], 4.24)
        self.assertIn("not a planet census", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_small_body_class(self):
        out = call("small_body_class", query="apo", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["orbit_class"], "APO")
        self.assertEqual(out["matched_rows"], 24811)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["class_counts_derived"],
                         {"APO": 2})
        self.assertEqual(out["rows"][0]["diameter_km"], 1.0)
        self.assertIsNone(out["rows"][1]["diameter_km"])
        self.assertIn("not a close-approach", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_successor29_caps_guard(self):
        self.assertFalse(call(
            "xray_flux_1day", limit=26)["ok"])
        self.assertFalse(call(
            "nearest_planets", limit=True)["ok"])
        self.assertFalse(call(
            "small_body_class", query="bogus")["ok"])
        self.assertFalse(call(
            "small_body_class", query="APO",
            limit=26)["ok"])

    def test_ask_parity_successor29(self):
        self.assertEqual(
            parse_ask("xray flux 1 day 5 rows"),
            {"action": "xray_flux_1day", "limit": 5})
        self.assertEqual(
            parse_ask("nearest planets 5 rows"),
            {"action": "nearest_planets", "limit": 5})
        self.assertEqual(
            parse_ask("small body class apo"),
            {"action": "small_body_class",
             "query": "APO", "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("stellar hosts")["action"],
            "stellar_hosts")
        self.assertEqual(
            parse_ask("small body query")["action"],
            "small_body_query")
        self.assertEqual(
            parse_ask("satellite positions 25544")
            ["action"], "satellite_positions")
        out = call("ask", text="nearest planets")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor29_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("xray_flux_1day",
                     "nearest_planets",
                     "small_body_class",
                     "stellar_hosts",
                     "satellite_positions"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("xray_flux_1day",
                       "nearest_planets",
                       "small_body_class"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
            self.assertIn(action + "_page_cap",
                          status["caps"])
        sources = call("sources")
        for action in ("xray_flux_1day",
                       "nearest_planets",
                       "small_body_class"):
            self.assertIn(action, sources["sources"])
            self.assertIn(action, sources["rungs"])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        for action in ("xray_flux_1day",
                       "nearest_planets",
                       "small_body_class"):
            self.assertIn("space." + action,
                          graph["outputs"])
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
            self.assertIn(action,
                          captured["parameters"]["action"])


class SpaceObservatorySuccessor30Tests(unittest.TestCase):
    """Temperate + multiplanet + SBDB group.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from exoplanetarchive pscomppars
    pl_eqt 200-320 (61 rows), stellarhosts
    sy_pnum>=6 (339 rows) and ssd-api sbdb_query
    sb-group=pha (count 2557) / neo (43738);
    injected evidence must read injected_fixture,
    never live. Same tool, same hosts, no keys,
    census delta zero. GOES differential-proton
    3-day and RTSW mag/wind 1m exceed the sealed
    1MB rung cap live and are not claimed; cap
    not raised. LL2 launch upcoming returned
    HTTP 429 on probe; intermittent debt named,
    no UUID guessed. TAP top-N ordering is not
    trusted: temperate planets are sorted by
    distance and multiplanet systems by planet
    count here. Equilibrium temperature is not
    habitability; pha membership is not an
    impact prediction.
    """

    def test_temperate_planets(self):
        out = call("temperate_planets", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["nearest_derived"],
                         "Proxima Cen b")
        self.assertEqual(out["rows"][0]["planet_name"],
                         "Proxima Cen b")
        self.assertEqual(
            out["rows"][0]["equilibrium_temp_k"], 234.0)
        self.assertIsNone(out["rows"][1]["radius_earth"])
        self.assertEqual(
            out["rows"][0]["distance_ly_derived"], 4.24)
        self.assertIn("not habitability", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_multiplanet_systems(self):
        out = call("multiplanet_systems", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_planet_count_derived"], 9)
        self.assertEqual(out["rows"][0]["hostname"],
                         "HD 10180")
        self.assertIsNone(out["rows"][0]["distance_pc"])
        self.assertIsNone(
            out["rows"][0]["distance_ly_derived"])
        self.assertIn("detection tally", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_small_body_group(self):
        out = call("small_body_group", query="PHA", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["group"], "pha")
        self.assertEqual(out["matched_rows"], 2557)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["class_counts_derived"],
                         {"APO": 2})
        self.assertEqual(out["rows"][0]["diameter_km"], 1.0)
        self.assertIsNone(out["rows"][1]["diameter_km"])
        self.assertIn("not an impact prediction",
                      out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_successor30_caps_guard(self):
        self.assertFalse(call(
            "temperate_planets", limit=26)["ok"])
        self.assertFalse(call(
            "multiplanet_systems", limit=True)["ok"])
        self.assertFalse(call(
            "small_body_group", query="mba")["ok"])
        self.assertFalse(call(
            "small_body_group", query="pha",
            limit=26)["ok"])

    def test_ask_parity_successor30(self):
        self.assertEqual(
            parse_ask("temperate planets 5 rows"),
            {"action": "temperate_planets", "limit": 5})
        self.assertEqual(
            parse_ask("multiplanet systems 5 rows"),
            {"action": "multiplanet_systems",
             "limit": 5})
        self.assertEqual(
            parse_ask("small body group pha"),
            {"action": "small_body_group",
             "query": "pha", "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("nearest planets")["action"],
            "nearest_planets")
        self.assertEqual(
            parse_ask("small body class apo")["action"],
            "small_body_class")
        self.assertEqual(
            parse_ask("stellar hosts")["action"],
            "stellar_hosts")
        out = call("ask", text="temperate planets")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor30_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("temperate_planets",
                     "multiplanet_systems",
                     "small_body_group",
                     "xray_flux_1day",
                     "nearest_planets",
                     "small_body_class"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("temperate_planets",
                       "multiplanet_systems",
                       "small_body_group"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
            self.assertIn(action + "_page_cap",
                          status["caps"])
        sources = call("sources")
        for action in ("temperate_planets",
                       "multiplanet_systems",
                       "small_body_group"):
            self.assertIn(action, sources["sources"])
            self.assertIn(action, sources["rungs"])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        for action in ("temperate_planets",
                       "multiplanet_systems",
                       "small_body_group"):
            self.assertIn("space." + action,
                          graph["outputs"])
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
            self.assertIn(action,
                          captured["parameters"]["action"])


if __name__ == "__main__":
    unittest.main()


class SpaceObservatorySuccessor31Tests(unittest.TestCase):
    """Hot jupiters + binary hosts + SBDB kind.

    Fixture shapes mirror the live payloads probed
    2026-12-26 from exoplanetarchive pscomppars
    pl_orbper<10/pl_rade>=8 (769 rows), stellarhosts
    sy_snum>=2 (4660 rows, 367393 bytes, inside the
    sealed 1MB rung cap, cap not raised) and ssd-api
    sbdb_query sb-kind=c (count 4099) / a (1604145);
    injected evidence must read injected_fixture,
    never live. Same tool, same hosts, no keys,
    census delta zero. LL2 launch upcoming returned
    HTTP 429 again on probe; intermittent anonymous
    debt named, not claimed, no UUID guessed. TAP
    top-N ordering is not trusted: hot jupiters are
    sorted by period and binary hosts by distance
    here. Period/radius cuts are a named selection,
    not a class boundary; a star count is not proof
    of a bound companion; kind membership is not an
    impact prediction.
    """

    def test_hot_jupiters(self):
        out = call("hot_jupiters", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["shortest_period_derived"],
                         "WASP-12b")
        self.assertEqual(out["rows"][0]["planet_name"],
                         "WASP-12b")
        self.assertIsNone(out["rows"][1]["mass_earth"])
        self.assertIn("not a physical class",
                      out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_binary_star_hosts(self):
        out = call("binary_star_hosts", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["max_star_count_derived"], 3)
        self.assertEqual(out["nearest_derived"],
                         "Kepler-444")
        self.assertEqual(out["rows"][0]["hostname"],
                         "Kepler-444")
        self.assertIn("not proof", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_small_body_kind(self):
        out = call("small_body_kind", query="C", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["kind"], "c")
        self.assertEqual(out["matched_rows"], 4099)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["class_counts_derived"],
                         {"HTC": 1, "ETc": 1})
        self.assertEqual(out["rows"][0]["diameter_km"],
                         11.0)
        self.assertIn("not an impact prediction",
                      out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_successor31_caps_guard(self):
        self.assertFalse(call(
            "hot_jupiters", limit=26)["ok"])
        self.assertFalse(call(
            "binary_star_hosts", limit=True)["ok"])
        self.assertFalse(call(
            "small_body_kind", query="x")["ok"])
        self.assertFalse(call(
            "small_body_kind", query="c",
            limit=26)["ok"])

    def test_ask_parity_successor31(self):
        self.assertEqual(
            parse_ask("hot jupiters 5 rows"),
            {"action": "hot_jupiters", "limit": 5})
        self.assertEqual(
            parse_ask("binary star hosts 5 rows"),
            {"action": "binary_star_hosts",
             "limit": 5})
        self.assertEqual(
            parse_ask("small body kind a"),
            {"action": "small_body_kind",
             "query": "a", "limit": 10})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("temperate planets")["action"],
            "temperate_planets")
        self.assertEqual(
            parse_ask("small body group pha")["action"],
            "small_body_group")
        self.assertEqual(
            parse_ask("stellar hosts")["action"],
            "stellar_hosts")
        out = call("ask", text="hot jupiters")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor31_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("hot_jupiters",
                     "binary_star_hosts",
                     "small_body_kind",
                     "temperate_planets",
                     "multiplanet_systems",
                     "small_body_group"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("hot_jupiters",
                       "binary_star_hosts",
                       "small_body_kind"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
            self.assertIn(action + "_page_cap",
                          status["caps"])
        sources = call("sources")
        for action in ("hot_jupiters",
                       "binary_star_hosts",
                       "small_body_kind"):
            self.assertIn(action, sources["sources"])
            self.assertIn(action, sources["rungs"])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        for action in ("hot_jupiters",
                       "binary_star_hosts",
                       "small_body_kind"):
            self.assertIn("space." + action,
                          graph["outputs"])
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
            self.assertIn(action,
                          captured["parameters"]["action"])



class SpaceObservatorySuccessor32Tests(unittest.TestCase):
    """Eccentric + super-earth + imaged planets.

    Fixture shapes mirror live payloads probed
    2026-12-26 from exoplanetarchive pscomppars
    pl_orbeccen>=0.6 (109 rows, 19007 bytes),
    pl_rade 1.25..2 + pl_orbper<100 (1204 rows,
    209715 bytes, inside sealed 1MB rung cap,
    cap not raised) and discoverymethod=Imaging
    (99 rows, 15204 bytes); injected evidence
    must read injected_fixture, never live. Same
    tool, same hosts, no keys, census delta zero.
    LL2 launch upcoming 429 debt named, not
    claimed, no UUID guessed. Unbounded pscomppars selection oversize against
    1MB cap, named not claimed. TAP top-N
    ordering not trusted: eccentric sorted by
    eccentricity, super-earth/imaged by distance
    here. Cuts are named selections, not class
    boundaries; radius is not habitability;
    discovery method is not proof of an image.
    """


    def test_eccentric_planets(self):
        out = call("eccentric_planets", limit=3)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["most_eccentric_derived"],
                         "HD 80606 b")
        self.assertEqual(out["rows"][0]["planet_name"],
                         "HD 80606 b")
        self.assertIsNone(out["rows"][2]["radius_earth"])
        self.assertIn("not a physical class",
                      out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")


    def test_super_earth_planets(self):
        out = call("super_earth_planets", limit=2)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["nearest_derived"],
                         "GJ 357 b")
        self.assertEqual(out["rows"][0]["planet_name"],
                         "GJ 357 b")
        self.assertIsNone(out["rows"][1]["mass_earth"])
        self.assertIn("not habitability", out["note"])
        self.assertIn("oversize", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")


    def test_imaged_planets(self):
        out = call("imaged_planets", limit=3)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["nearest_derived"],
                         "Beta Pic b")
        self.assertEqual(out["rows"][0]["planet_name"],
                         "Beta Pic b")
        self.assertIsNone(
            out["rows"][2]["orbital_period_days"])
        self.assertIn("not proof", out["note"])
        self.assertIn("oversize", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")


    def test_successor32_caps_guard(self):
        self.assertFalse(call(
            "eccentric_planets", limit=26)["ok"])
        self.assertFalse(call(
            "super_earth_planets", limit=True)["ok"])
        self.assertFalse(call(
            "imaged_planets", limit=26)["ok"])
        self.assertFalse(call(
            "imaged_planets", limit=0)["ok"])

    def test_ask_parity_successor32(self):
        self.assertEqual(
            parse_ask("eccentric planets 5 rows"),
            {"action": "eccentric_planets", "limit": 5})
        self.assertEqual(
            parse_ask("super earth planets 5 rows"),
            {"action": "super_earth_planets",
             "limit": 5})
        self.assertEqual(
            parse_ask("imaged planets 5 rows"),
            {"action": "imaged_planets", "limit": 5})
        self.assertEqual(
            parse_ask("hot jupiters 5 rows"),
            {"action": "hot_jupiters", "limit": 5})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("temperate planets")["action"],
            "temperate_planets")
        self.assertEqual(
            parse_ask("small body group pha")["action"],
            "small_body_group")
        self.assertEqual(
            parse_ask("stellar hosts")["action"],
            "stellar_hosts")
        out = call("ask", text="eccentric planets")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor32_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("hot_jupiters",
                     "binary_star_hosts",
                     "small_body_kind",
                     "temperate_planets",
                     "multiplanet_systems",
                     "small_body_group"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("eccentric_planets",
                       "super_earth_planets",
                       "imaged_planets"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
            self.assertIn(action + "_page_cap",
                          status["caps"])
        sources = call("sources")
        for action in ("eccentric_planets",
                       "super_earth_planets",
                       "imaged_planets"):
            self.assertIn(action, sources["sources"])
            self.assertIn(action, sources["rungs"])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        for action in ("eccentric_planets",
                       "super_earth_planets",
                       "imaged_planets"):
            self.assertIn("space." + action,
                          graph["outputs"])
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
            self.assertIn(action,
                          captured["parameters"]["action"])

class SpaceObservatorySuccessor33Tests(unittest.TestCase):
    """Microlensing + pulsar-timing + astrometry planets.

    Fixture shapes mirror live payloads probed
    2026-12-26 from exoplanetarchive pscomppars
    discoverymethod=Microlensing (296 rows,
    50530 bytes), Pulsar Timing (8 rows, 1314
    bytes) and Astrometry (17 rows, 2730 bytes),
    inside sealed 1MB rung cap, cap not raised;
    injected evidence must read
    injected_fixture, never live. Same tool,
    same hosts, no keys, census delta zero.
    LL2 429 debt named, not claimed, no UUID
    guessed. Unbounded pscomppars selection
    oversize against 1MB cap, named not
    claimed. TAP top-N ordering not trusted:
    rows sorted by distance here. Discovery
    method is a catalog label, not proof of
    re-observation, a surface or habitability.
    """


    def test_microlensing_planets(self):
        out = call("microlensing_planets", limit=3)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["nearest_derived"],
                         "TCP J05074264+2447555 b")
        self.assertIsNone(
            out["rows"][0]["orbital_period_days"])
        self.assertIn("not proof", out["note"])
        self.assertIn("oversize", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")


    def test_pulsar_timing_planets(self):
        out = call("pulsar_timing_planets", limit=3)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["nearest_derived"],
                         "PSR J2322-2650 b")
        self.assertIn("not proof", out["note"])
        self.assertIn("oversize", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")


    def test_astrometry_planets(self):
        out = call("astrometry_planets", limit=3)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["nearest_derived"],
                         "GJ 896 A b")
        self.assertIsNone(
            out["rows"][1]["orbital_period_days"])
        self.assertIn("not proof", out["note"])
        self.assertIn("oversize", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")


    def test_successor33_caps_guard(self):
        self.assertFalse(call(
            "microlensing_planets", limit=26)["ok"])
        self.assertFalse(call(
            "pulsar_timing_planets", limit=True)["ok"])
        self.assertFalse(call(
            "astrometry_planets", limit=26)["ok"])
        self.assertFalse(call(
            "astrometry_planets", limit=0)["ok"])

    def test_ask_parity_successor33(self):
        self.assertEqual(
            parse_ask("microlensing planets 5 rows"),
            {"action": "microlensing_planets",
             "limit": 5})
        self.assertEqual(
            parse_ask("pulsar timing planets 5 rows"),
            {"action": "pulsar_timing_planets",
             "limit": 5})
        self.assertEqual(
            parse_ask("astrometry planets 5 rows"),
            {"action": "astrometry_planets",
             "limit": 5})
        self.assertEqual(
            parse_ask("imaged planets 5 rows"),
            {"action": "imaged_planets", "limit": 5})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("eccentric planets")["action"],
            "eccentric_planets")
        self.assertEqual(
            parse_ask("stellar hosts")["action"],
            "stellar_hosts")
        out = call("ask", text="microlensing planets")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor33_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("microlensing_planets",
                     "pulsar_timing_planets",
                     "astrometry_planets",
                     "eccentric_planets",
                     "imaged_planets"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("microlensing_planets",
                       "pulsar_timing_planets",
                       "astrometry_planets"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
            self.assertIn(action + "_page_cap",
                          status["caps"])
        sources = call("sources")
        for action in ("microlensing_planets",
                       "pulsar_timing_planets",
                       "astrometry_planets"):
            self.assertIn(action, sources["sources"])
            self.assertIn(action, sources["rungs"])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        for action in ("microlensing_planets",
                       "pulsar_timing_planets",
                       "astrometry_planets"):
            self.assertIn("space." + action,
                          graph["outputs"])
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
            self.assertIn(action,
                          captured["parameters"]["action"])


class SpaceObservatorySuccessor34Tests(unittest.TestCase):
    """Transit/eclipse timing + orbital brightness planets.

    Fixture shapes mirror live payloads probed
    2026-12-26 from exoplanetarchive pscomppars
    discoverymethod=Transit Timing Variations
    (29 rows, 5027 bytes), Eclipse Timing
    Variations (17 rows, 3003 bytes) and Orbital
    Brightness Modulation (9 rows, 1621 bytes),
    inside sealed 1MB rung cap, cap not raised;
    injected evidence must read
    injected_fixture, never live. Same tool,
    same hosts, no keys, census delta zero.
    LL2 429 debt named, not claimed, no UUID
    guessed. Unbounded pscomppars selection
    bounded by 1MB cap; oversize would fail
    named at the rung, named not claimed. TAP
    top-N ordering not trusted: rows sorted by
    distance here. Discovery method is a
    catalog label, not proof of habitability
    or a surface.
    """


    def test_transit_timing_planets(self):
        out = call("transit_timing_planets", limit=3)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["nearest_derived"], "AU Mic d")
        self.assertIsNone(
            out["rows"][2]["orbital_period_days"])
        self.assertIn("not proof", out["note"])
        self.assertIn("1MB", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")


    def test_eclipse_timing_planets(self):
        out = call("eclipse_timing_planets", limit=3)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["nearest_derived"], "RR Cae b")
        self.assertIn("not proof", out["note"])
        self.assertIn("1MB", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")


    def test_orbital_brightness_planets(self):
        out = call("orbital_brightness_planets", limit=3)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched_rows"], 3)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["nearest_derived"],
                         "KIC 5479689 b")
        self.assertIsNone(
            out["rows"][2]["orbital_period_days"])
        self.assertIn("not proof", out["note"])
        self.assertIn("1MB", out["note"])
        self.assertEqual(
            out["rows"][0]["provenance"]["evidence"],
            "injected_fixture")


    def test_successor34_caps_guard(self):
        self.assertFalse(call(
            "transit_timing_planets", limit=26)["ok"])
        self.assertFalse(call(
            "eclipse_timing_planets", limit=True)["ok"])
        self.assertFalse(call(
            "orbital_brightness_planets", limit=26)["ok"])
        self.assertFalse(call(
            "orbital_brightness_planets", limit=0)["ok"])

    def test_ask_parity_successor34(self):
        self.assertEqual(
            parse_ask("transit timing planets 5 rows"),
            {"action": "transit_timing_planets",
             "limit": 5})
        self.assertEqual(
            parse_ask("eclipse timing planets 5 rows"),
            {"action": "eclipse_timing_planets",
             "limit": 5})
        self.assertEqual(
            parse_ask("orbital brightness planets 5 rows"),
            {"action": "orbital_brightness_planets",
             "limit": 5})
        self.assertEqual(
            parse_ask("astrometry planets 5 rows"),
            {"action": "astrometry_planets",
             "limit": 5})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("next eclipse")["action"],
            "eclipses")
        self.assertEqual(
            parse_ask("microlensing planets")["action"],
            "microlensing_planets")
        out = call("ask", text="transit timing planets")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_successor34_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        for lane in ("transit_timing_planets",
                     "eclipse_timing_planets",
                     "orbital_brightness_planets",
                     "astrometry_planets",
                     "microlensing_planets"):
            self.assertTrue(out[lane]["ok"], lane)
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        status = call("status")
        for action in ("transit_timing_planets",
                       "eclipse_timing_planets",
                       "orbital_brightness_planets"):
            self.assertIn(action, status["actions"])
            self.assertIn(action, ACTIONS)
            self.assertIn(action + "_page_cap",
                          status["caps"])
        sources = call("sources")
        for action in ("transit_timing_planets",
                       "eclipse_timing_planets",
                       "orbital_brightness_planets"):
            self.assertIn(action, sources["sources"])
            self.assertIn(action, sources["rungs"])
        self.assertEqual(
            sorted(sources["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com",
             "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        for action in ("transit_timing_planets",
                       "eclipse_timing_planets",
                       "orbital_brightness_planets"):
            self.assertIn("space." + action,
                          graph["outputs"])
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
            self.assertIn(action,
                          captured["parameters"]["action"])

class SpaceObservatoryPeopleStationsConjunctionsPlanTests(
        unittest.TestCase):
    """people_in_space / stations / conjunctions / plan slice."""

    def test_people_rows_durations_anomaly_named(self):
        out = call("people_in_space", limit=10)
        self.assertTrue(out["ok"])
        self.assertEqual(out["total_in_space_as_published"], 12)
        self.assertEqual(out["count"], 3)
        self.assertTrue(out["more_named"])
        self.assertEqual(out["skipped_nameless_rows"], 1)
        self.assertEqual(
            out["in_space_false_anomalies_in_page"], 1)
        self.assertIn("never", out["anomaly_note"])
        ada, boris, chen = out["people"]
        self.assertEqual(ada["agency"], "NASA")
        self.assertEqual(ada["nationality"], ["American"])
        self.assertEqual(ada["time_in_space_days_approx"],
                         400.5)
        self.assertEqual(ada["eva_time_days_approx"], 2.12)
        self.assertTrue(ada["bio"]["truncated_named"])
        self.assertEqual(ada["bio"]["full_chars"], 400)
        self.assertEqual(ada["provenance"]["evidence"],
                         "injected_fixture")
        # Unparseable duration: raw preserved, parsed null.
        self.assertEqual(boris["time_in_space_raw"],
                         "not-a-duration")
        self.assertIsNone(boris["time_in_space_days_approx"])
        self.assertIsNone(boris["first_flight_utc"])
        self.assertEqual(chen["time_in_space_days_approx"],
                         365.25)
        self.assertEqual(chen["eva_time_days_approx"], 1.0)
        self.assertIs(chen["in_space_as_published"], False)

    def test_people_query_filter_zero_and_caps(self):
        out = call("people_in_space", query="roscosmos")
        self.assertEqual([r["name"] for r in out["people"]],
                         ["Boris Example"])
        out = call("people_in_space", query="martian")
        self.assertTrue(out["ok"])
        self.assertTrue(out["zero_results_named"])
        self.assertFalse(call("people_in_space", limit=26)["ok"])
        self.assertFalse(
            call("people_in_space", query="x" * 201)["ok"])

    def test_stations_active_first_owners_expeditions(self):
        out = call("stations", limit=10)
        self.assertTrue(out["ok"])
        self.assertEqual([r["name"] for r in out["stations"]],
                         ["ISS Example", "Mir Example"])
        iss, mir = out["stations"]
        self.assertTrue(iss["active_as_published"])
        self.assertEqual(iss["owners"], ["NASA", "ESA"])
        self.assertEqual(iss["active_expeditions_count"], 1)
        self.assertEqual(iss["active_expeditions"],
                         ["Expedition 99"])
        self.assertEqual(iss["orbit"], "LEO")
        self.assertFalse(mir["active_as_published"])
        self.assertTrue(mir["description"]["truncated_named"])
        self.assertIsNone(mir["orbit"])
        self.assertEqual(iss["provenance"]["evidence"],
                         "injected_fixture")
        out = call("stations", query="esa")
        self.assertEqual([r["name"] for r in out["stations"]],
                         ["ISS Example"])
        out = call("stations", query="atlantis")
        self.assertTrue(out["zero_results_named"])

    def test_stations_truncation_named_not_silent(self):
        big = dict(STATIONS, count=40)
        out = space_observatory(
            "stations", limit=2, _fetch=lambda url: big,
            _now=lambda: NOW)
        self.assertTrue(out["ok"])
        self.assertTrue(out["more_named"])
        self.assertIn("page cap", out["truncation_note"])
        bad = space_observatory(
            "stations", _fetch=lambda url: {"nope": []},
            _now=lambda: NOW)
        self.assertFalse(bad["ok"])
        self.assertEqual(bad["error_kind"], "rung_failed")

    def test_conjunctions_great_conjunction_anchor(self):
        # Jupiter-Saturn great conjunction: 2020-12-21 evening
        # Americas (2020-12-22 ~00:40 UTC), separation ~0.1 deg.
        start = datetime(2020, 12, 1,
                         tzinfo=timezone.utc).timestamp()
        out = space_observatory(
            "conjunctions", query="jupiter", days=40, limit=5,
            sort="dist", _now=lambda: start)
        self.assertTrue(out["ok"])
        first = out["conjunctions"][0]
        self.assertEqual(first["bodies"], ["Jupiter", "Saturn"])
        self.assertLess(first["separation_deg_approx"], 0.3)
        self.assertTrue(first["closest_utc_approx"].startswith(
            ("2020-12-21", "2020-12-22")))
        self.assertEqual(first["provenance"]["evidence"],
                         "local_computed")

    def test_conjunctions_venus_jupiter_and_kinds(self):
        # Venus-Jupiter conjunction 2025-08-12, ~0.9 deg.
        start = datetime(2025, 8, 1,
                         tzinfo=timezone.utc).timestamp()
        out = space_observatory(
            "conjunctions", query="planet", days=25, limit=5,
            sort="dist", _now=lambda: start)
        pairs = [tuple(r["bodies"]) for r in out["conjunctions"]]
        self.assertIn(("Venus", "Jupiter"), pairs)
        row = out["conjunctions"][pairs.index(
            ("Venus", "Jupiter"))]
        self.assertLess(row["separation_deg_approx"], 1.5)
        self.assertTrue(row["closest_utc_approx"].startswith(
            "2025-08-1"))
        self.assertTrue(all(
            r["kind"] == "planet_planet"
            for r in out["conjunctions"]))
        out = call("conjunctions", query="moon", days=60,
                   limit=5)
        self.assertTrue(all(
            r["kind"] == "planet_moon"
            and r["threshold_deg"] == 10.0
            for r in out["conjunctions"]))
        out = call("conjunctions", query="sun", days=90,
                   limit=5)
        self.assertTrue(all(
            "glare" in r["visibility_note"]
            for r in out["conjunctions"]))

    def test_conjunctions_caps_bad_query_zero_named(self):
        self.assertFalse(call("conjunctions", days=367)["ok"])
        self.assertFalse(call("conjunctions", days=0)["ok"])
        self.assertFalse(
            call("conjunctions", query="pluto")["ok"])
        self.assertFalse(
            call("conjunctions", sort="size")["ok"])
        out = call("conjunctions", query="neptune", days=2)
        self.assertTrue(out["ok"])
        self.assertTrue(out["zero_results_named"])
        self.assertIn("closest", out["zero_note"])
        closest = out["closest_approach_in_window"]
        self.assertIsNotNone(closest)
        self.assertFalse(closest["within_threshold"])

    def test_conjunctions_observer_darkness(self):
        out = call("conjunctions", days=30, limit=3,
                   latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"])
        self.assertGreaterEqual(out["count"], 1)
        row = out["conjunctions"][0]
        self.assertIn("darkness", row["observer"])
        for body in row["bodies"]:
            self.assertIn(
                "elevation_deg",
                row["observer"]["bodies"][body])

    def test_observing_plan_lagos_ranked_components(self):
        out = call("observing_plan", latitude=6.45,
                   longitude=3.39, limit=8)
        self.assertTrue(out["ok"])
        window = out["darkness_window"]
        self.assertEqual(window["kind"], "astronomical_night")
        self.assertGreater(window["duration_hours_approx"], 5)
        self.assertGreater(out["total_above_threshold"], 20)
        scores = [r["score_approx"] for r in out["targets"]]
        self.assertEqual(scores, sorted(scores, reverse=True))
        for row in out["targets"]:
            self.assertGreater(row["best_elevation_deg"], 10)
            comp = row["score_components"]
            self.assertAlmostEqual(
                comp["altitude_0_40"] + comp["brightness_0_35"]
                + comp["class_bonus"] + comp["moon_penalty"],
                row["score_approx"], delta=0.31)
            self.assertEqual(row["provenance"]["evidence"],
                             "local_computed")
        self.assertIn("light pollution", out["model_note"])

    def test_observing_plan_filter_and_refusals(self):
        out = call("observing_plan", latitude=6.45,
                   longitude=3.39, query="deep_sky", limit=3)
        self.assertTrue(all(r["kind"] == "deep_sky"
                            for r in out["targets"]))
        out = call("observing_plan", latitude=6.45,
                   longitude=3.39, query="planets", limit=10)
        self.assertTrue(all(r["kind"] == "planet"
                            for r in out["targets"]))
        self.assertFalse(call("observing_plan")["ok"])
        self.assertFalse(call(
            "observing_plan", latitude=6.45)["ok"])
        self.assertFalse(call(
            "observing_plan", latitude=6.45, longitude=3.39,
            query="galaxies")["ok"])

    def test_observing_plan_white_nights_named(self):
        june = datetime(2026, 6, 21, 12,
                        tzinfo=timezone.utc).timestamp()
        out = space_observatory(
            "observing_plan", latitude=78.2, longitude=15.6,
            limit=5, _now=lambda: june)
        self.assertTrue(out["ok"])
        window = out["darkness_window"]
        self.assertEqual(
            window["kind"],
            "no_astronomical_night_darkest_window")
        self.assertIn("white nights", window["regime_note"])
        self.assertIn("darkest_sun_elevation_deg", window)

    def test_ask_people_stations_conjunctions_plan(self):
        self.assertEqual(parse_ask("who is in space")["action"],
                         "people_in_space")
        self.assertEqual(parse_ask("people in space")["action"],
                         "people_in_space")
        self.assertEqual(parse_ask("space stations")["action"],
                         "stations")
        parsed = parse_ask("conjunctions next 90 days")
        self.assertEqual((parsed["action"], parsed["days"]),
                         ("conjunctions", 90))
        parsed = parse_ask("jupiter conjunctions closest")
        self.assertEqual(
            (parsed["query"], parsed["sort"]),
            ("jupiter", "dist"))
        self.assertEqual(
            parse_ask("moon conjunctions")["query"], "moon")
        parsed = parse_ask("observing plan at 6.45, 3.39")
        self.assertEqual(parsed["action"], "observing_plan")
        self.assertEqual(parsed["latitude"], 6.45)
        self.assertEqual(
            parse_ask("what can i see tonight at 6.45, 3.39")
            ["action"], "observing_plan")
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("where is the space station")["action"],
            "iss")
        self.assertEqual(
            parse_ask("planets tonight at 6.45, 3.39")
            ["action"], "planets")
        self.assertEqual(parse_ask("moon phase")["action"],
                         "moon")
        self.assertEqual(parse_ask("where is jupiter")["action"],
                         "planets")
        self.assertEqual(parse_ask("solar eclipse")["action"],
                         "eclipses")
        out = call("ask", text="who is in space")
        self.assertTrue(out["ok"])
        out = call("ask",
                   text="observing plan at 6.45, 3.39")
        self.assertTrue(out["ok"])

    def test_sky_brief_includes_conjunctions_and_plan(self):
        out = call("sky_brief", latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"])
        self.assertTrue(out["conjunctions"]["ok"])
        self.assertTrue(out["observing_plan"]["ok"])
        out = call("sky_brief")
        self.assertTrue(out["ok"])
        self.assertFalse(out["observing_plan"]["ok"])
        self.assertIn("named not faked",
                      out["observing_plan"]["error"])

    def test_status_sources_register_new_surface(self):
        out = call("status")
        for action in ("people_in_space", "stations",
                       "conjunctions", "observing_plan"):
            self.assertIn(action, out["actions"])
        self.assertEqual(out["caps"]["conjunction_days"],
                         "1..366")
        out = call("sources")
        self.assertIn("conjunctions",
                      out["local_actions_no_network"])
        self.assertIn("observing_plan",
                      out["local_actions_no_network"])
        self.assertNotIn("people_in_space",
                         out["local_actions_no_network"])
        self.assertEqual(
            sorted(out["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com", "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatoryCometsAuroraAlertsWindowsTests(
        unittest.TestCase):
    """comets / aurora / alerts / launch_windows slice."""

    def test_comets_rows_uncertainty_no_diameter(self):
        out = call("comets", days=180, limit=10,
                   max_dist_au=0.5, sort="dist")
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 2)
        self.assertEqual(out["total_in_window"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["closest"]["designation"],
                         "C/2026 A1")
        pimentel = out["approaches"][0]
        self.assertEqual(pimentel["fullname"],
                         "P/2020 G1 (Pimentel)")
        self.assertEqual(pimentel["close_approach_utc"],
                         "2027-01-30T22:41:00Z")
        self.assertAlmostEqual(
            pimentel["distance_uncertainty_width_au"],
            0.0130381, places=6)
        self.assertGreater(
            pimentel["distance_uncertainty_width_km"], 0)
        self.assertIsNone(pimentel["absolute_magnitude_h"])
        self.assertIsNone(pimentel["diameter_estimate"])
        self.assertIn("does not apply",
                      pimentel["diameter_note"])
        self.assertEqual(pimentel["provenance"]["evidence"],
                         "injected_fixture")
        self.assertIn("not perihelion", out["note"])

    def test_comets_query_zero_and_caps(self):
        out = call("comets", query="pimentel", days=180,
                   max_dist_au=0.5)
        self.assertEqual([r["designation"]
                          for r in out["approaches"]],
                         ["2020 G1"])
        out = call("comets", query="halley", days=180,
                   max_dist_au=0.5)
        self.assertTrue(out["zero_results_named"])
        self.assertFalse(call("comets", days=367)["ok"])
        self.assertFalse(call("comets", days=0)["ok"])
        self.assertFalse(
            call("comets", max_dist_au=0.6)["ok"])
        self.assertFalse(call("comets", sort="size")["ok"])
        self.assertFalse(
            call("comets", query="x" * 201)["ok"])

    def test_aurora_blocks_observer_verdicts(self):
        out = call("aurora", hours=48, latitude=64.1,
                   longitude=-21.9)
        self.assertTrue(out["ok"])
        # Observed 03:00 block excluded; two forecast blocks.
        self.assertEqual(out["count"], 2)
        first = out["blocks"][0]
        self.assertEqual(first["kp"], 5.33)
        self.assertEqual(first["noaa_scale_as_published"],
                         "G1")
        self.assertEqual(first["g_scale_derived"], "G1 storm")
        self.assertEqual(out["storm_blocks_kp_ge_5"], 1)
        self.assertEqual(out["peak_kp_block"]["kp"], 5.33)
        obs = first["observer"]
        self.assertGreater(obs["latitude_margin_deg_approx"],
                           5)
        self.assertLess(
            obs["sun_elevation_at_midpoint_deg_approx"], -12)
        self.assertIn("plausible", obs["verdict_heuristic"])
        self.assertEqual(first["provenance"]["evidence"],
                         "injected_fixture")
        self.assertIn("never guaranteed", out["note"])
        # Low latitude in daylight: bright-sky verdict named.
        out = call("aurora", hours=48, latitude=6.45,
                   longitude=3.39)
        verdict = out["blocks"][0]["observer"][
            "verdict_heuristic"]
        self.assertIn("too bright", verdict)
        # No observer: still answers, no verdict invented.
        out = call("aurora", hours=48)
        self.assertTrue(out["ok"])
        self.assertNotIn("observer", out["blocks"][0])

    def test_aurora_caps_and_stale_rung_named(self):
        self.assertFalse(call("aurora", hours=73)["ok"])
        self.assertFalse(call("aurora", hours=0)["ok"])
        self.assertFalse(
            call("aurora", latitude=64.1)["ok"])
        stale = [{"time_tag": "2026-12-20T00:00:00",
                  "kp": 3.0, "observed": "predicted",
                  "noaa_scale": None}]
        out = space_observatory(
            "aurora", _fetch=lambda url: stale,
            _now=lambda: NOW)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error_kind"], "rung_failed")
        self.assertIn("stale", out["error"])

    def test_alerts_parse_classes_scales_window(self):
        out = call("space_weather_alerts", days=7, limit=10)
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 3)
        self.assertEqual(out["outside_window_named"], 1)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["active_warning_yes_count"], 1)
        self.assertEqual(
            out["counts_by_noaa_scale"], {"G2": 1, "G3": 1})
        continued, warning, watch = out["alerts"]
        self.assertEqual(continued["message_class"],
                         "Continued Alert")
        self.assertTrue(continued["continued"])
        self.assertEqual(continued["serial_number"], "3793")
        self.assertEqual(
            continued["continuation_of_serial"], "3792")
        self.assertEqual(warning["message_class"], "Warning")
        self.assertEqual(warning["noaa_scale"], "G2")
        self.assertEqual(warning["valid_from_raw"],
                         "2026 Dec 26 0600 UTC")
        self.assertEqual(watch["message_class"], "Watch")
        self.assertEqual(
            continued["provenance"]["evidence"],
            "injected_fixture")

    def test_alerts_filters_zero_and_caps(self):
        out = call("space_weather_alerts", query="g", days=7)
        self.assertEqual(out["count"], 2)
        out = call("space_weather_alerts", query="warning",
                   days=7)
        self.assertEqual([r["product_id"]
                          for r in out["alerts"]], ["K06W"])
        out = call("space_weather_alerts", query="r", days=7)
        self.assertTrue(out["zero_results_named"])
        self.assertFalse(
            call("space_weather_alerts", days=31)["ok"])
        self.assertFalse(
            call("space_weather_alerts",
                 query="everything")["ok"])

    def test_launch_windows_states_precision_probability(self):
        out = call("launch_windows", limit=10)
        self.assertTrue(out["ok"])
        self.assertEqual(out["count"], 3)
        self.assertEqual(out["skipped_nameless_rows"], 1)
        self.assertEqual(out["open_now_count"], 1)
        self.assertEqual(out["instantaneous_count"], 1)
        self.assertEqual(out["with_probability_count"], 1)
        self.assertEqual(
            out["with_weather_concerns_count"], 1)
        self.assertTrue(out["more_named"])
        electron, falcon, ariane = out["windows"]
        self.assertEqual(electron["window_state"],
                         "open_now_as_published")
        self.assertEqual(
            electron["window_duration_minutes"], 120.0)
        self.assertTrue(electron["net_inside_window"])
        self.assertEqual(electron["probability_percent"], 80)
        self.assertEqual(
            electron["weather_concerns"]["text"],
            "Cumulus cloud rule")
        self.assertIsNone(electron["hold_reason"])
        self.assertEqual(electron["pad_latitude"], -39.26)
        self.assertTrue(falcon["instantaneous_window"])
        self.assertIsNone(falcon["probability_percent"])
        self.assertIsNone(falcon["precision_note"])
        self.assertIn("coarser", ariane["precision_note"])
        self.assertTrue(ariane["tbd_date"])
        self.assertEqual(out["next_window"]["name"],
                         "Falcon 9 | Starlink")
        self.assertEqual(
            electron["provenance"]["evidence"],
            "injected_fixture")

    def test_launch_windows_query_zero_and_caps(self):
        out = call("launch_windows", query="spacex")
        self.assertEqual([r["name"] for r in out["windows"]],
                         ["Falcon 9 | Starlink"])
        out = call("launch_windows", query="kourou")
        self.assertEqual(out["count"], 1)
        out = call("launch_windows", query="atlantis")
        self.assertTrue(out["zero_results_named"])
        self.assertFalse(
            call("launch_windows", query="x" * 201)["ok"])
        self.assertFalse(call("launch_windows", limit=26)["ok"])

    def test_ask_comets_aurora_alerts_windows(self):
        parsed = parse_ask("comets near earth next 180 days")
        self.assertEqual(
            (parsed["action"], parsed["days"],
             parsed["max_dist_au"]), ("comets", 180, 0.5))
        parsed = parse_ask("aurora tonight at 64.1, -21.9")
        self.assertEqual(parsed["action"], "aurora")
        self.assertEqual(parsed["latitude"], 64.1)
        self.assertEqual(
            parse_ask("northern lights next 48 hours")
            ["action"], "aurora")
        self.assertEqual(
            parse_ask("space weather alerts")["action"],
            "space_weather_alerts")
        parsed = parse_ask("geomagnetic warnings")
        self.assertEqual(
            (parsed["action"], parsed["query"]),
            ("space_weather_alerts", "g"))
        parsed = parse_ask("launch windows for spacex")
        self.assertEqual(
            (parsed["action"], parsed["query"]),
            ("launch_windows", "spacex"))
        # Predecessor routes unshadowed.
        self.assertEqual(parse_ask("space weather")["action"],
                         "solar")
        self.assertEqual(parse_ask("next launches")["action"],
                         "launches")
        self.assertEqual(
            parse_ask("asteroids near earth next 14 days")
            ["action"], "neo")
        self.assertEqual(
            parse_ask("meteor showers next 60 days")["action"],
            "meteors")
        self.assertEqual(parse_ask("who is in space")["action"],
                         "people_in_space")
        out = call("ask",
                   text="comets near earth next 180 days")
        self.assertTrue(out["ok"])
        out = call("ask", text="space weather alerts")
        self.assertTrue(out["ok"])

    def test_sky_brief_includes_comets_and_aurora(self):
        out = call("sky_brief", latitude=64.1,
                   longitude=-21.9)
        self.assertTrue(out["ok"])
        self.assertTrue(out["comets"]["ok"])
        self.assertTrue(out["aurora"]["ok"])
        self.assertNotIn("comets", out["rungs_failed"])
        self.assertNotIn("aurora", out["rungs_failed"])

    def test_status_sources_register_new_surface(self):
        out = call("status")
        for action in ("comets", "aurora",
                       "space_weather_alerts",
                       "launch_windows"):
            self.assertIn(action, out["actions"])
        self.assertEqual(out["caps"]["comet_days"], "1..366")
        self.assertEqual(out["caps"]["aurora_hours"], "1..72")
        self.assertEqual(out["caps"]["alert_days"], "1..30")
        out = call("sources")
        for action in ("comets", "aurora",
                       "space_weather_alerts",
                       "launch_windows"):
            self.assertIn(action, out["sources"])
            self.assertNotIn(
                action, out["local_actions_no_network"])
        # No new hosts: same allowlist as predecessor.
        self.assertEqual(
            sorted(out["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com", "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        self.assertIn("comets", ACTIONS)


class SpaceObservatoryAsteroidWindStationTests(
        unittest.TestCase):
    """asteroid_detail / solar_wind_detail / station_passes."""

    def test_asteroid_detail_rows_moid_no_derived_diameter(self):
        out = call("asteroid_detail", query="99942")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["fullname"],
                         "99942 Apophis (2004 MN4)")
        self.assertEqual(out["orbit_class_code"], "ATE")
        self.assertTrue(out["pha"])
        self.assertAlmostEqual(out["moid_au"], 0.00029)
        self.assertGreater(out["moid_lunar"], 0)
        self.assertEqual(
            out["elements"]["a"]["value"], 0.922)
        self.assertEqual(
            out["elements"]["a"]["provenance"]["evidence"],
            "injected_fixture")
        self.assertEqual(out["diameter_km_as_published"], 0.34)
        self.assertIn("not derived", out["diameter_note"])
        self.assertIn("not a predicted close approach",
                      out["note"])
        self.assertEqual(out["provenance"]["evidence"],
                         "injected_fixture")

    def test_asteroid_detail_ambiguous_and_caps(self):
        out = call("asteroid_detail", query="2026")
        self.assertFalse(out["ok"])
        self.assertIn("candidates", out["error"])
        self.assertFalse(call("asteroid_detail")["ok"])
        self.assertFalse(
            call("asteroid_detail", query="x" * 201)["ok"])

    def test_solar_wind_detail_window_stats_nulls(self):
        out = call("solar_wind_detail", hours=1, limit=10)
        self.assertTrue(out["ok"], out)
        # 00:00 row is outside the 1h window from 06:00;
        # window keeps >= cutoff, malformed row counted.
        self.assertEqual(out["matched_in_window"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["latest"]["bz_nt"], -2.0)
        self.assertTrue(out["latest"]["bz_southward"])
        self.assertIsNone(out["latest"]["speed_km_s"])
        self.assertEqual(out["speed_km_s_max"], 520.0)
        self.assertEqual(out["bz_nt_min"], -6.5)
        self.assertEqual(out["southward_bz_samples"], 2)
        self.assertIn("no storm forecast", out["note"])
        self.assertEqual(
            out["samples"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_solar_wind_caps_refuse_named(self):
        self.assertFalse(call("solar_wind_detail", hours=2)["ok"])
        self.assertFalse(call("solar_wind_detail", hours=0)["ok"])
        self.assertFalse(
            call("solar_wind_detail", hours="1")["ok"])

    def test_station_passes_all_stations_next(self):
        out = call("station_passes", latitude=6.45,
                   longitude=3.39, hours=24)
        self.assertTrue(out["ok"], out)
        self.assertEqual(
            [s["station"] for s in out["stations"]],
            ["iss", "tiangong", "hubble"])
        self.assertEqual(out["stations_failed"], {})
        self.assertEqual(
            out["total_passes"],
            sum(s["pass_count"] for s in out["stations"]))
        if out["next_pass"] is not None:
            self.assertIn(out["next_pass"]["station"],
                          ("iss", "tiangong", "hubble"))
        self.assertIn("not a visible-pass promise",
                      out["note"])
        self.assertEqual(out["provenance"]["evidence"],
                         "injected_fixture")

    def test_station_passes_point_and_caps(self):
        self.assertFalse(call("station_passes", hours=24)["ok"])
        self.assertFalse(call(
            "station_passes", latitude=6.45, longitude=3.39,
            hours=73)["ok"])
        self.assertFalse(call(
            "station_passes", latitude=91, longitude=3.39)["ok"])

    def test_ask_parity_new_actions(self):
        self.assertEqual(
            parse_ask("asteroid 99942"),
            {"action": "asteroid_detail", "query": "99942"})
        self.assertEqual(
            parse_ask("solar wind last 1 hours"),
            {"action": "solar_wind_detail", "hours": 1})
        out = parse_ask("station passes at 6.45, 3.39")
        self.assertEqual(out["action"], "station_passes")
        self.assertEqual(out["latitude"], 6.45)
        # Existing neo phrasing still routes to neo.
        self.assertEqual(
            parse_ask("asteroids near earth")["action"], "neo")

    def test_sky_brief_includes_new_lanes(self):
        out = call("sky_brief", latitude=6.45, longitude=3.39)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["solar_wind_detail"]["ok"])
        self.assertTrue(out["station_passes"]["ok"])
        self.assertNotIn("solar_wind_detail",
                         out["rungs_failed"])
        self.assertNotIn("station_passes", out["rungs_failed"])

    def test_status_sources_register_new_surface(self):
        out = call("status")
        for action in ("asteroid_detail", "solar_wind_detail",
                       "station_passes"):
            self.assertIn(action, out["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(out["caps"]["solar_wind_hours"],
                         "1..1")
        self.assertEqual(
            out["caps"]["station_pass_objects"],
            ["iss", "tiangong", "hubble"])
        out = call("sources")
        for action in ("asteroid_detail", "solar_wind_detail",
                       "station_passes"):
            self.assertIn(action, out["sources"])
            self.assertNotIn(
                action, out["local_actions_no_network"])
        self.assertEqual(
            sorted(out["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com", "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])


class SpaceObservatorySuccessor8Tests(unittest.TestCase):
    """close_approach_detail / flare_activity /
    satellite_search (successor 8)."""

    def test_close_approach_detail_rows_closest_next(self):
        out = call("close_approach_detail", query="99942",
                   days=366, max_dist_au=0.5, limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["count"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 1)
        self.assertEqual(out["closest"]["distance_au"],
                         0.0002541)
        self.assertEqual(
            out["closest"]["fullname"],
            "99942 Apophis (2004 MN4)")
        self.assertGreater(
            out["closest"]["distance_uncertainty_width_au"],
            0)
        self.assertEqual(out["next"]["close_approach_utc"],
                         "2026-12-31T00:00:00Z")
        self.assertIn("estimate, not a measurement",
                      out["closest"]["diameter_estimate"]
                      ["basis"])
        self.assertIn("not an impact prediction",
                      out["note"])
        self.assertEqual(
            out["approaches"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_close_approach_detail_caps(self):
        self.assertFalse(
            call("close_approach_detail", days=366,
                 max_dist_au=0.5)["ok"])
        self.assertFalse(call(
            "close_approach_detail", query="99942",
            days=367, max_dist_au=0.5)["ok"])
        self.assertFalse(call(
            "close_approach_detail", query="99942",
            days=366, max_dist_au=0.6)["ok"])
        self.assertFalse(call(
            "close_approach_detail", query="x" * 201,
            days=366, max_dist_au=0.5)["ok"])

    def test_flare_activity_class_peak_counts(self):
        out = call("flare_activity", hours=24, limit=10)
        self.assertTrue(out["ok"], out)
        # 2026-12-25T05:00 is outside 24h from 12-26T06:00;
        # short band + malformed rows counted separately.
        self.assertEqual(out["matched_in_window"], 2)
        self.assertEqual(out["other_energy_band_rows"], 1)
        self.assertEqual(out["skipped_malformed_rows"], 2)
        self.assertEqual(out["latest"]["flare_class_derived"],
                         "M1.5")
        self.assertEqual(out["peak"]["flux_w_m2"], 1.5e-5)
        self.assertEqual(
            out["samples_at_or_above_c_class"], 2)
        self.assertEqual(
            out["samples_at_or_above_m_class"], 1)
        self.assertIsNone(
            out["latest"]["observed_flux_w_m2"])
        self.assertIn("not a flare-event catalog",
                      out["note"])
        self.assertEqual(
            out["samples"][0]["provenance"]["evidence"],
            "injected_fixture")

    def test_flare_activity_caps(self):
        self.assertFalse(call("flare_activity", hours=25)["ok"])
        self.assertFalse(call("flare_activity", hours=0)["ok"])
        self.assertFalse(
            call("flare_activity", hours="24")["ok"])

    def test_satellite_search_rows_regime_invalid(self):
        out = call("satellite_search", query="starlink",
                   limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["matched"], 2)
        self.assertEqual(out["skipped_invalid_rows"], 1)
        first = out["satellites"][0]
        self.assertEqual(first["satellite"],
                         "STARLINK-1007")
        self.assertEqual(first["norad_id"], 44713)
        self.assertEqual(first["orbital_regime"], "LEO")
        self.assertGreater(first["period_minutes"], 90)
        self.assertLess(first["perigee_altitude_km"],
                        first["apogee_altitude_km"] + 50)
        self.assertEqual(first["provenance"]["evidence"],
                         "injected_fixture")
        limited = call("satellite_search", query="starlink",
                       limit=1)
        self.assertTrue(limited["more_named"])
        self.assertEqual(limited["count"], 1)

    def test_satellite_search_caps_and_guard(self):
        self.assertFalse(call("satellite_search")["ok"])
        self.assertFalse(call(
            "satellite_search", query="x" * 201)["ok"])
        self.assertFalse(call(
            "satellite_search",
            query="starlink;DROP")["ok"])

    def test_ask_parity_successor8(self):
        parsed = parse_ask(
            "close approaches for 99942 next 366 days")
        self.assertEqual(parsed["action"],
                         "close_approach_detail")
        self.assertEqual(parsed["query"], "99942")
        self.assertEqual(parsed["days"], 366)
        self.assertEqual(
            parse_ask("solar flares last 24 hours"),
            {"action": "flare_activity", "hours": 24})
        self.assertEqual(
            parse_ask("satellite search starlink"),
            {"action": "satellite_search",
             "query": "starlink"})
        # Predecessor routes unshadowed.
        self.assertEqual(parse_ask("asteroid 99942")["action"],
                         "asteroid_detail")
        self.assertEqual(
            parse_ask("asteroids near earth")["action"],
            "neo")
        self.assertEqual(parse_ask("space weather")["action"],
                         "solar")
        self.assertEqual(
            parse_ask("where is hubble")["action"],
            "satellite")
        out = call("ask", text="solar flares last 24 hours")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_flare_lane(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["flare_activity"]["ok"])
        self.assertNotIn("flare_activity",
                         out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        out = call("status")
        for action in ("close_approach_detail",
                       "flare_activity",
                       "satellite_search"):
            self.assertIn(action, out["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(out["caps"]["close_approach_days"],
                         "1..366")
        self.assertEqual(out["caps"]["flare_hours"], "1..24")
        out = call("sources")
        for action in ("close_approach_detail",
                       "flare_activity",
                       "satellite_search"):
            self.assertIn(action, out["sources"])
            self.assertNotIn(
                action, out["local_actions_no_network"])
        # No new hosts/keys: same allowlist as predecessor.
        self.assertEqual(
            sorted(out["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com", "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        # Graph declaration: all six dimensions, new outputs.
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        import sys
        import types
        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        self.assertEqual(
            set(graph),
            {"inputs", "outputs", "cost", "latency",
             "idempotency", "surfaces"})
        for output in ("space.close_approach_detail",
                       "space.flare_activity",
                       "space.satellite_search"):
            self.assertIn(output, graph["outputs"])
        self.assertFalse(captured["needs_brain"])
        for action in ("close_approach_detail",
                       "flare_activity",
                       "satellite_search"):
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")


class SpaceObservatorySuccessor9Tests(unittest.TestCase):
    """proton_flux / solar_regions / satellite_group."""

    def test_proton_flux_s_scale_peak_counts(self):
        out = call("proton_flux", hours=24, limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["energy_band"], ">=10 MeV")
        self.assertEqual(out["matched_in_window"], 2)
        self.assertEqual(out["other_energy_band_rows"], 1)
        self.assertEqual(out["skipped_malformed_rows"], 2)
        self.assertEqual(out["latest"]["flux_pfu"], 150.0)
        self.assertEqual(out["peak"]["flux_pfu"], 150.0)
        self.assertEqual(out["s_scale_derived"], "S2")
        self.assertEqual(
            out["samples_at_or_above_s1_threshold"], 2)
        self.assertIn("labelled derived", out["note"])
        self.assertEqual(
            out["samples"][0]["provenance"]["evidence"],
            "injected_fixture")
        band = call("proton_flux", query=">=100 MeV",
                    hours=24, limit=10)
        self.assertEqual(band["matched_in_window"], 1)
        self.assertEqual(band["s_scale_derived"], "S2")

    def test_proton_flux_caps_and_band_guard(self):
        self.assertFalse(call("proton_flux", hours=25)["ok"])
        self.assertFalse(call("proton_flux", hours=0)["ok"])
        self.assertFalse(call(
            "proton_flux", query=">=7 MeV")["ok"])
        self.assertFalse(call(
            "proton_flux", query="x" * 201)["ok"])

    def test_solar_regions_latest_date_summary(self):
        out = call("solar_regions", limit=10, sort="area")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["observed_date"], "2026-12-26")
        self.assertEqual(out["matched"], 2)
        self.assertEqual(out["regions_on_latest_date"], 2)
        self.assertEqual(out["skipped_malformed_rows"], 2)
        self.assertEqual(out["regions"][0]["region"], 4598)
        self.assertEqual(out["largest_by_area"]["region"],
                         4598)
        self.assertEqual(out["total_area_millionths"], 270)
        self.assertEqual(out["total_spots"], 17)
        self.assertEqual(out["regions_with_m_or_x_events"], 1)
        self.assertIsNone(out["regions"][1]["mag_class"])
        self.assertIn("never invented", out["note"])
        self.assertEqual(
            out["regions"][0]["provenance"]["evidence"],
            "injected_fixture")
        filtered = call("solar_regions", query="4597")
        self.assertEqual(filtered["matched"], 1)
        limited = call("solar_regions", limit=1, sort="area")
        self.assertTrue(limited["more_named"])

    def test_solar_regions_caps_and_sort_guard(self):
        self.assertFalse(call(
            "solar_regions", query="x" * 201)["ok"])
        self.assertFalse(call(
            "solar_regions", sort="loud")["ok"])
        by_region = call("solar_regions", sort="region")
        self.assertEqual(
            [r["region"] for r in by_region["regions"]],
            [4597, 4598])

    def test_satellite_group_rows_regimes_freshness(self):
        out = call("satellite_group", query="stations",
                   limit=10)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["group"], "stations")
        self.assertEqual(out["matched"], 2)
        self.assertEqual(out["skipped_invalid_rows"], 1)
        self.assertEqual(out["satellites"][0]["satellite"],
                         "ISS (ZARYA)")
        self.assertEqual(out["by_orbital_regime"], {"LEO": 2})
        self.assertEqual(out["inclination_deg_range"],
                         [41.47, 51.63])
        self.assertLess(out["freshest_elements_age_hours"],
                        out["stalest_elements_age_hours"])
        self.assertEqual(
            out["satellites"][0]["provenance"]["evidence"],
            "injected_fixture")
        limited = call("satellite_group", query="stations",
                       limit=1)
        self.assertTrue(limited["more_named"])

    def test_satellite_group_closed_allowlist(self):
        for query in ("active", "starlink", "stations;DROP",
                      ""):
            out = call("satellite_group", query=query)
            self.assertFalse(out["ok"], query)
        self.assertFalse(call(
            "satellite_group", query="x" * 201)["ok"])
        out = call("satellite_group", query="GPS_OPS")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["group"], "gps-ops")

    def test_ask_parity_successor9(self):
        self.assertEqual(
            parse_ask("proton flux last 24 hours"),
            {"action": "proton_flux", "hours": 24})
        self.assertEqual(
            parse_ask("proton flux >=100 MeV last 6 hours"),
            {"action": "proton_flux", "hours": 6,
             "query": ">=100 MeV"})
        self.assertEqual(parse_ask("solar regions"),
                         {"action": "solar_regions",
                          "sort": "area"})
        self.assertEqual(parse_ask("active region 4598"),
                         {"action": "solar_regions",
                          "sort": "area", "query": "4598"})
        self.assertEqual(
            parse_ask("satellite group stations"),
            {"action": "satellite_group",
             "query": "stations"})
        # Predecessor routes unshadowed.
        self.assertEqual(
            parse_ask("solar flares last 24 hours")["action"],
            "flare_activity")
        self.assertEqual(
            parse_ask("satellite search starlink")["action"],
            "satellite_search")
        self.assertEqual(parse_ask("space weather")["action"],
                         "solar")
        self.assertEqual(
            parse_ask("where is hubble")["action"],
            "satellite")
        out = call("ask", text="solar regions")
        self.assertTrue(out["ok"], out)

    def test_sky_brief_includes_proton_and_regions_lanes(self):
        out = call("sky_brief", latitude=6.45,
                   longitude=3.39)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["proton_flux"]["ok"])
        self.assertTrue(out["solar_regions"]["ok"])
        self.assertTrue(out["flare_activity"]["ok"])
        for lane in ("proton_flux", "solar_regions"):
            self.assertNotIn(lane, out["rungs_failed"])

    def test_status_sources_register_graph_surface(self):
        out = call("status")
        for action in ("proton_flux", "solar_regions",
                       "satellite_group"):
            self.assertIn(action, out["actions"])
            self.assertIn(action, ACTIONS)
        self.assertEqual(out["caps"]["proton_hours"], "1..24")
        self.assertIn("stations",
                      out["caps"]["satellite_groups"])
        self.assertNotIn("active",
                         out["caps"]["satellite_groups"])
        out = call("sources")
        for action in ("proton_flux", "solar_regions",
                       "satellite_group"):
            self.assertIn(action, out["sources"])
            self.assertNotIn(
                action, out["local_actions_no_network"])
        self.assertEqual(
            sorted(out["allowed_hosts"]),
            ["api.wheretheiss.at", "celestrak.org",
             "exoplanetarchive.ipac.caltech.edu",
             "ll.thespacedevs.com", "services.swpc.noaa.gov",
             "ssd-api.jpl.nasa.gov"])
        from nomorals.tools.space_observatory import register
        captured = {}

        class FakeRegistry:
            def register(self, name, **kwargs):
                captured["name"] = name
                captured.update(kwargs)

                def deco(fn):
                    return fn
                return deco

        core = types.ModuleType("nomorals.core")
        policy = types.ModuleType("nomorals.core.policy")

        class Capability:
            NET_OUT = "net_out"
            MEM_READ = "mem_read"

        policy.Capability = Capability
        saved = {k: sys.modules.get(k) for k in
                 ("nomorals.core", "nomorals.core.policy")}
        sys.modules["nomorals.core"] = core
        sys.modules["nomorals.core.policy"] = policy
        try:
            register(FakeRegistry())
        finally:
            for key, value in saved.items():
                if value is None:
                    sys.modules.pop(key, None)
                else:
                    sys.modules[key] = value
        graph = captured["metadata"]["graph"]
        self.assertEqual(
            set(graph),
            {"inputs", "outputs", "cost", "latency",
             "idempotency", "surfaces"})
        for output in ("space.proton_flux",
                       "space.solar_regions",
                       "space.satellite_group"):
            self.assertIn(output, graph["outputs"])
        self.assertFalse(captured["needs_brain"])
        for action in ("proton_flux", "solar_regions",
                       "satellite_group"):
            self.assertEqual(
                captured["action_capabilities"][action],
                "net_out")
