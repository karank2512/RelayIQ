"""Hand-author data/heldout_snapshot_20261203.json in the collector's format.

Same approach as data/public_snapshot_20261203.json for the first eval set:
records are hand-authored from public registry data (SEC EDGAR submissions +
company_tickers, GLEIF LEI records, Wikidata items). Every record carries a
`_curation` note stating its basis. SEC data for many rows was observed live
from EDGAR tickers/submissions on 2026-12-03; fields not observed are left null.
Replace by running public_snapshot_collector when a live pass is permitted.

Per row:
  S = (cik, name, city, state, inc, sic, [tickers])   -> sec {chosen, candidates}
  SX = [(cik, name, [tickers])]                       -> extra sec candidates (traps)
  G = [(name, jurisdiction, city, region, country)]   -> gleif candidates
  W = [(id, label, desc, [websites], city, state, year)] -> wikidata details
"""
import json
from pathlib import Path

DATA = {}


def rec(id, S=None, SX=None, G=None, W=None, sec_note=None, wd_note=None, gleif_note=None):
    DATA[id] = dict(S=S, SX=SX or [], G=G or [], W=W or [],
                    sec_note=sec_note, wd_note=wd_note, gleif_note=gleif_note)


# ---------------- clean ----------------
rec("boeing",
    S=("0000012927", "BOEING CO", "ARLINGTON", "VA", "DE", "3721", ["BA"]),
    G=[("The Boeing Company", "US-DE", "ARLINGTON", "US-VA", "US")],
    W=[("Q212431", "Boeing", "American aerospace and defense corporation",
        ["https://www.boeing.com/"], "Arlington", "Virginia", 1916)])
rec("pepsico",
    S=("0000077476", "PEPSICO INC", "PURCHASE", "NY", "NC", "2080", ["PEP"]),
    G=[("PepsiCo, Inc.", "US-NC", "PURCHASE", "US-NY", "US")],
    W=[("Q163116", "PepsiCo", "American multinational food and beverage corporation",
        ["https://www.pepsico.com/"], "Purchase", "New York", 1965)])
rec("ibm",
    S=("0000051143", "INTERNATIONAL BUSINESS MACHINES CORP", "ARMONK", "NY", "NY", "3570", ["IBM"]),
    G=[("International Business Machines Corporation", "US-NY", "ARMONK", "US-NY", "US")],
    W=[("Q37156", "IBM", "American multinational technology corporation",
        ["https://www.ibm.com/"], "Armonk", "New York", 1911)])
rec("visa",
    S=("0001403161", "VISA INC.", "SAN FRANCISCO", "CA", "DE", "7389", ["V"]),
    G=[("Visa Inc.", "US-DE", "SAN FRANCISCO", "US-CA", "US")],
    W=[("Q328756", "Visa Inc.", "American multinational financial services corporation",
        ["https://www.visa.com/"], "San Francisco", "California", 1958)])
rec("exxonmobil",
    S=("0002115436", "ExxonMobil Holdings Corp", "SPRING", "TX", "TX", "2911", ["XOM"]),
    SX=[("0000034088", "EXXON MOBIL CORP", [])],
    G=[("Exxon Mobil Corporation", "US-TX", "SPRING", "US-TX", "US")],
    W=[("Q156238", "ExxonMobil", "American multinational oil and gas corporation",
        ["https://corporate.exxonmobil.com/", "https://www.exxonmobil.com/"], "Spring", "Texas", 1999)],
    sec_note="live submissions 2026-12-03: 2115436 ExxonMobil Holdings Corp XOM (Spring TX); old 34088 EXXON MOBIL CORP still resolves, no ticker")
rec("mcdonalds",
    S=("0000063908", "MCDONALDS CORP", "CHICAGO", "IL", "DE", "5812", ["MCD"]),
    G=[("McDonald's Corporation", "US-DE", "CHICAGO", "US-IL", "US")],
    W=[("Q38076", "McDonald's", "American fast food corporation",
        ["https://www.mcdonalds.com/"], "Chicago", "Illinois", 1955)])
rec("tsmc",
    S=("0001046179", "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD", "HSINCHU", "F1", "TW", "3674", ["TSM"]),
    G=[("Taiwan Semiconductor Manufacturing Company Limited", "TW", "HSINCHU", "TW-HSZ", "TW")],
    W=[("Q739923", "TSMC", "Taiwanese semiconductor foundry",
        ["https://www.tsmc.com/"], "Hsinchu", "Taiwan", 1987)])
rec("sanofi",
    S=("0001121404", "Sanofi", "PARIS", "I0", "FR", "2834", ["SNY"]),
    G=[("Sanofi", "FR", "PARIS", "FR-75", "FR")],
    W=[("Q579205", "Sanofi", "French multinational pharmaceutical company",
        ["https://www.sanofi.com/"], "Paris", "Île-de-France", 1973)])
rec("diageo",
    S=("0000835403", "DIAGEO PLC", "LONDON", "X0", "GB", "2080", ["DEO"]),
    G=[("Diageo plc", "GB", "LONDON", "GB-LND", "GB")],
    W=[("Q666803", "Diageo", "British multinational alcoholic beverage company",
        ["https://www.diageo.com/"], "London", "England", 1997)])
rec("america-movil",
    S=("0001129137", "AMERICA MOVIL SAB DE CV/", "MEXICO CITY", "O5", "MX", "4813", ["AMX", "AMOV"]),
    G=[("América Móvil, S.A.B. de C.V.", "MX", "MEXICO CITY", "MX-CMX", "MX")],
    W=[("Q465084", "América Móvil", "Mexican telecommunications corporation",
        ["https://www.americamovil.com/"], "Mexico City", "Mexico City", 2000)])
rec("nestle",
    G=[("Nestlé S.A.", "CH", "VEVEY", "CH-VD", "CH")],
    W=[("Q160746", "Nestlé", "Swiss multinational food and drink company",
        ["https://www.nestle.com/"], "Vevey", "Vaud", 1866)])
rec("tesco",
    G=[("Tesco plc", "GB", "WELWYN GARDEN CITY", "GB-ENG", "GB")],
    W=[("Q487494", "Tesco", "British multinational groceries and general merchandise retailer",
        ["https://www.tesco.com/"], "Welwyn Garden City", "England", 1919)])

# ---------------- same_name ----------------
rec("merck-us",
    S=("0000310158", "Merck & Co., Inc.", "RAHWAY", "NJ", "NJ", "2834", ["MRK"]),
    G=[("Merck & Co., Inc.", "US-NJ", "RAHWAY", "US-NJ", "US"),
       ("Merck KGaA", "DE", "DARMSTADT", "DE-HE", "DE")],
    W=[("Q126973", "Merck & Co.", "American multinational pharmaceutical company",
        ["https://www.merck.com/"], "Rahway", "New Jersey", 1891),
       ("Q150441", "Merck KGaA", "German multinational science and technology company",
        ["https://www.emdgroup.com/"], "Darmstadt", "Hesse", 1668)])
rec("merck-kgaa",
    G=[("Merck KGaA", "DE", "DARMSTADT", "DE-HE", "DE")],
    W=[("Q150441", "Merck KGaA", "German multinational science and technology company",
        ["https://www.emdgroup.com/", "https://www.merckgroup.com/"], "Darmstadt", "Hesse", 1668),
       ("Q126973", "Merck & Co.", "American multinational pharmaceutical company",
        ["https://www.merck.com/"], "Rahway", "New Jersey", 1891)])
rec("prudential-fin",
    S=("0001137774", "PRUDENTIAL FINANCIAL INC", "NEWARK", "NJ", "NJ", "6311", ["PRU"]),
    G=[("Prudential Financial, Inc.", "US-NJ", "NEWARK", "US-NJ", "US"),
       ("Prudential plc", "GB", "LONDON", "GB-LND", "GB")],
    W=[("Q607187", "Prudential Financial", "American insurance company",
        ["https://www.prudential.com/"], "Newark", "New Jersey", 1875),
       ("Q1435127", "Prudential plc", "British multinational insurance company",
        ["https://www.prudentialplc.com/"], "London", "England", 1848)])
rec("prudential-plc",
    S=("0001116578", "PRUDENTIAL PLC", "LONDON", "X0", "GB", "6311", ["PUK"]),
    G=[("Prudential plc", "GB", "LONDON", "GB-LND", "GB"),
       ("Prudential Financial, Inc.", "US-NJ", "NEWARK", "US-NJ", "US")],
    W=[("Q1435127", "Prudential plc", "British multinational insurance company",
        ["https://www.prudentialplc.com/"], "London", "England", 1848)])
rec("volvo",
    G=[("AB Volvo", "SE", "GOTHENBURG", "SE-O", "SE")],
    W=[("Q164552", "Volvo", "Swedish multinational manufacturing corporation",
        ["https://www.volvogroup.com/", "https://www.volvo.com/"], "Gothenburg", "Västra Götaland", 1927),
       ("Q174185", "Volvo Cars", "Swedish automobile manufacturer",
        ["https://www.volvocars.com/"], "Gothenburg", "Västra Götaland", 1927)])
rec("rolls-royce",
    G=[("Rolls-Royce Holdings plc", "GB", "LONDON", "GB-LND", "GB")],
    W=[("Q234539", "Rolls-Royce Holdings", "British aerospace and defence company",
        ["https://www.rolls-royce.com/"], "London", "England", 1906),
       ("CURATED:rolls-royce-motor-cars", "Rolls-Royce Motor Cars",
        "British luxury car maker, BMW subsidiary",
        ["https://www.rolls-roycemotorcars.com/"], "Goodwood", "England", 1998)])
rec("pandora",
    S=("0001505880", "Pandora A/S / ADR", "COPENHAGEN", "O5", "DK", "3911", ["PNDRY"]),
    G=[("Pandora A/S", "DK", "COPENHAGEN", "DK-84", "DK")],
    W=[("Q827758", "Pandora A/S", "Danish jewellery manufacturer and retailer",
        ["https://pandoragroup.com/", "https://pandora.net/"], "Copenhagen", "Capital Region of Denmark", 1982),
       ("Q3559839", "Pandora", "American music streaming service, subsidiary of Sirius XM",
        ["https://www.pandora.com/"], "Oakland", "California", 2000)])
rec("compass",
    S=("0001563190", "Compass, Inc.", "NEW YORK", "NY", "DE", "6531", ["COMP"]),
    G=[("Compass, Inc.", "US-DE", "NEW YORK", "US-NY", "US"),
       ("Compass Group PLC", "GB", "CHERTSEY", "GB-ENG", "GB")],
    W=[("Q28034610", "Compass", "American real estate technology company",
        ["https://www.compass.com/"], "New York City", "New York", 2012),
       ("Q29814", "Compass Group", "British multinational contract foodservice company",
        ["https://www.compass-group.com/"], "Chertsey", "England", 1941)])
rec("planet",
    S=("0001836833", "Planet Labs PBC", "SAN FRANCISCO", "CA", "DE", "7375", ["PL"]),
    G=[("Planet Labs PBC", "US-DE", "SAN FRANCISCO", "US-CA", "US")],
    W=[("Q23010556", "Planet Labs", "American public benefit corporation operating imaging satellites",
        ["https://www.planet.com/"], "San Francisco", "California", 2010),
       ("Q1087380", "Planet Fitness", "American fitness center franchisor",
        ["https://www.planetfitness.com/"], "Hampton", "New Hampshire", 1992)])
rec("snap",
    S=("0001564408", "Snap Inc", "SANTA MONICA", "CA", "DE", "7370", ["SNAP"]),
    G=[("Snap Inc.", "US-DE", "SANTA MONICA", "US-CA", "US"),
       ("Snap-on Incorporated", "US-WI", "KENOSHA", "US-WI", "US")],
    W=[("Q22907179", "Snap Inc.", "American camera and social media company",
        ["https://www.snap.com/"], "Santa Monica", "California", 2011),
       ("Q1717921", "Snap-on", "American tool manufacturer",
        ["https://www.snapon.com/"], "Kenosha", "Wisconsin", 1920)])
rec("amc",
    S=("0001411579", "AMC ENTERTAINMENT HOLDINGS, INC.", "LEAWOOD", "KS", "DE", "7830", ["AMC"]),
    G=[("AMC Entertainment Holdings, Inc.", "US-DE", "LEAWOOD", "US-KS", "US"),
       ("AMC Networks Inc.", "US-NY", "NEW YORK", "US-NY", "US")],
    W=[("Q4656935", "AMC Theatres", "American movie theater chain",
        ["https://www.amctheatres.com/"], "Leawood", "Kansas", 1920),
       ("Q786900", "AMC Networks", "American entertainment company",
        ["https://www.amcnetworks.com/"], "New York City", "New York", 1980)])
rec("apollo",
    S=("0001858681", "Apollo Global Management, Inc.", "NEW YORK", "NY", "DE", "6282", ["APO"]),
    G=[("Apollo Global Management, Inc.", "US-DE", "NEW YORK", "US-NY", "US")],
    W=[("Q4780718", "Apollo Global Management", "American alternative asset manager",
        ["https://www.apollo.com/"], "New York City", "New York", 1990),
       ("CURATED:apollo-hospitals", "Apollo Hospitals", "Indian hospital chain",
        ["https://www.apollohospitals.com/"], "Chennai", "Tamil Nadu", 1983)])
rec("vertex",
    S=("0001806837", "Vertex, Inc.", "KING OF PRUSSIA", "PA", "DE", "7372", ["VERX"]),
    SX=[("0000875320", "VERTEX PHARMACEUTICALS INC / MA", ["VRTX"])],
    G=[("Vertex, Inc.", "US-DE", "KING OF PRUSSIA", "US-PA", "US"),
       ("Vertex Pharmaceuticals Incorporated", "US-MA", "BOSTON", "US-MA", "US")],
    W=[("CURATED:vertex-inc", "Vertex Inc.", "American tax technology company",
        ["https://www.vertexinc.com/", "https://www.vertex.com/"], "King of Prussia", "Pennsylvania", 1978),
       ("Q2744099", "Vertex Pharmaceuticals", "American biotech company",
        ["https://www.vrtx.com/"], "Boston", "Massachusetts", 1989)],
    wd_note="wbsearchentities 'Vertex' observed live 2026-12-03: Vertex Pharmaceuticals Q2744099 is the top hit; Vertex Inc. has no Wikidata item -> CURATED id")
rec("constellation-brands",
    S=("0000016918", "CONSTELLATION BRANDS, INC.", "VICTOR", "NY", "NY", "2084", ["STZ"]),
    G=[("Constellation Brands, Inc.", "US-NY", "VICTOR", "US-NY", "US")],
    W=[("Q5164340", "Constellation Brands", "American beverage alcohol company",
        ["https://www.cbrands.com/"], "Victor", "New York", 1945),
       ("Q110861459", "Constellation Energy", "American energy company spun off from Exelon",
        ["https://www.constellationenergy.com/"], "Baltimore", "Maryland", 2022)])
rec("constellation-energy",
    S=("0001868275", "Constellation Energy Corp", "BALTIMORE", "MD", "PA", "4911", ["CEG"]),
    G=[("Constellation Energy Corporation", "US-PA", "BALTIMORE", "US-MD", "US")],
    W=[("Q110861459", "Constellation Energy", "American energy company spun off from Exelon",
        ["https://www.constellationenergy.com/"], "Baltimore", "Maryland", 2022),
       ("Q5164340", "Constellation Brands", "American beverage alcohol company",
        ["https://www.cbrands.com/"], "Victor", "New York", 1945)])
rec("siemens",
    G=[("Siemens Aktiengesellschaft", "DE", "MUNICH", "DE-BY", "DE"),
       ("Siemens Healthineers AG", "DE", "ERLANGEN", "DE-BY", "DE"),
       ("Siemens Energy AG", "DE", "MUNICH", "DE-BY", "DE")],
    W=[("Q68326", "Siemens", "German multinational technology conglomerate",
        ["https://www.siemens.com/"], "Munich", "Bavaria", 1847),
       ("Q1681014", "Siemens Healthineers", "German medical technology company",
        ["https://www.siemens-healthineers.com/"], "Erlangen", "Bavaria", 2015),
       ("Q55259100", "Siemens Energy", "German energy technology company",
        ["https://www.siemens-energy.com/"], "Munich", "Bavaria", 2020)])
rec("fox",
    S=("0001754301", "Fox Corp", "NEW YORK", "NY", "DE", "4833", ["FOXA", "FOX"]),
    G=[("Fox Corporation", "US-DE", "NEW YORK", "US-NY", "US")],
    W=[("Q64539559", "Fox Corporation", "American mass media company",
        ["https://www.foxcorporation.com/", "https://www.fox.com/"], "New York City", "New York", 2019),
       ("Q3422227", "Foxconn", "Taiwanese electronics manufacturer",
        ["https://www.foxconn.com/"], "New Taipei", "Taiwan", 1974)])
rec("zoominfo",
    S=("0001794515", "ZoomInfo Technologies Inc.", "VANCOUVER", "WA", "DE", "7372", ["GTM"]),
    G=[("ZoomInfo Technologies Inc.", "US-DE", "VANCOUVER", "US-WA", "US")],
    W=[("Q96100384", "ZoomInfo", "American software and data company",
        ["https://www.zoominfo.com/"], "Vancouver", "Washington", 2007),
       ("Q64316751", "Zoom Communications", "American videoconferencing company",
        ["https://www.zoom.us/"], "San Jose", "California", 2011)])
rec("zoom",
    S=("0001585521", "Zoom Communications, Inc.", "SAN JOSE", "CA", "DE", "7372", ["ZM"]),
    G=[("Zoom Communications, Inc.", "US-DE", "SAN JOSE", "US-CA", "US")],
    W=[("Q64316751", "Zoom Communications", "American videoconferencing company (renamed from Zoom Video Communications 2024)",
        ["https://www.zoom.us/"], "San Jose", "California", 2011),
       ("Q96100384", "ZoomInfo", "American software and data company",
        ["https://www.zoominfo.com/"], "Vancouver", "Washington", 2007)])
rec("samsung",
    G=[("Samsung Electronics Co., Ltd.", "KR", "SUWON", "KR-41", "KR")],
    W=[("Q207342", "Samsung Electronics", "South Korean multinational electronics corporation",
        ["https://www.samsung.com/"], "Suwon", "Gyeonggi Province", 1969),
       ("Q1065434", "Samsung", "South Korean multinational conglomerate (chaebol)",
        ["https://www.samsung.com/"], "Seoul", "Seoul", 1938)])
rec("delta-electronics",
    G=[("Delta Electronics, Inc.", "TW", "TAIPEI", "TW-TPE", "TW")],
    W=[("Q714031", "Delta Electronics", "Taiwanese electronics manufacturing company",
        ["https://www.deltaww.com/"], "Taipei", "Taiwan", 1971),
       ("Q188920", "Delta Air Lines", "major airline of the United States",
        ["https://www.delta.com/"], "Atlanta", "Georgia", 1924)])
rec("norwegian-cruise",
    S=("0001513761", "Norwegian Cruise Line Holdings Ltd.", "MIAMI", "FL", "DE", "4400", ["NCLH"]),
    G=[("Norwegian Cruise Line Holdings Ltd.", "US-DE", "MIAMI", "US-FL", "US")],
    W=[("Q1289501", "Norwegian Cruise Line Holdings", "American cruise line holding company",
        ["https://www.nclhltd.com/", "https://www.nclh.com/"], "Miami", "Florida", 1966),
       ("Q1336678", "Norwegian Air Shuttle", "Norwegian low-cost airline",
        ["https://www.norwegian.com/"], "Fornebu", "Akershus", 1993)])
rec("marriott-vacations",
    S=("0001524358", "MARRIOTT VACATIONS WORLDWIDE Corp", "ORLANDO", "FL", "DE", "7011", ["VAC"]),
    G=[("Marriott Vacations Worldwide Corporation", "US-DE", "ORLANDO", "US-FL", "US"),
       ("Marriott International, Inc.", "US-DE", "BETHESDA", "US-MD", "US")],
    W=[("Q6774193", "Marriott Vacations Worldwide", "American timeshare company",
        ["https://www.marriottvacationsworldwide.com/"], "Orlando", "Florida", 2011),
       ("Q2062168", "Marriott International", "American multinational hospitality company",
        ["https://www.marriott.com/"], "Bethesda", "Maryland", 1927)])
rec("reliance-steel",
    S=("0000861884", "RELIANCE, INC.", "SCOTTSDALE", "AZ", "DE", "5051", ["RS"]),
    G=[("Reliance, Inc.", "US-DE", "SCOTTSDALE", "US-AZ", "US"),
       ("Reliance Industries Limited", "IN", "MUMBAI", "IN-MH", "IN")],
    W=[("Q7311031", "Reliance, Inc.", "American metals service center company (renamed from Reliance Steel & Aluminum 2024)",
        ["https://www.rsac.com/"], "Scottsdale", "Arizona", 1939),
       ("Q1410524", "Reliance Industries", "Indian multinational conglomerate",
        ["https://www.ril.com/"], "Mumbai", "Maharashtra", 1966)],
    wd_note="wbsearchentities 'Reliance Steel' observed live 2026-12-03: top hit Q7311031 Reliance, Inc. (steel manufacturer)")
rec("reliance-industries",
    S=("0000861884", "RELIANCE, INC.", "SCOTTSDALE", "AZ", "DE", "5051", ["RS"]),
    SX=[("0001812727", "Reliance Global Group, Inc.", ["RELI"])],
    G=[("Reliance Industries Limited", "IN", "MUMBAI", "IN-MH", "IN"),
       ("Reliance, Inc.", "US-DE", "SCOTTSDALE", "US-AZ", "US")],
    W=[("Q1410524", "Reliance Industries", "Indian multinational conglomerate",
        ["https://www.ril.com/"], "Mumbai", "Maharashtra", 1966),
       ("Q7311031", "Reliance, Inc.", "American metals service center company",
        ["https://www.rsac.com/"], "Scottsdale", "Arizona", 1939)],
    sec_note="'Reliance' name-lookup binds RELIANCE, INC. (RS) - the US company, not the intended Indian one")

# ---------------- subsidiary ----------------
rec("t-mobile",
    S=("0001283699", "T-Mobile US, Inc.", "BELLEVUE", "WA", "DE", "4812", ["TMUS"]),
    G=[("T-Mobile US, Inc.", "US-DE", "BELLEVUE", "US-WA", "US"),
       ("Deutsche Telekom AG", "DE", "BONN", "DE-NW", "DE")],
    W=[("Q611905", "T-Mobile US", "American wireless network operator",
        ["https://www.t-mobile.com/"], "Bellevue", "Washington", 1994)])
rec("ambev",
    S=("0001565025", "AMBEV S.A.", "SAO PAULO", "D5", "BR", "2080", ["ABEV"]),
    G=[("Ambev S.A.", "BR", "SAO PAULO", "BR-SP", "BR"),
       ("Anheuser-Busch InBev SA/NV", "BE", "LEUVEN", "BE-VBR", "BE")],
    W=[("Q470783", "Ambev", "Brazilian brewing company, subsidiary of AB InBev",
        ["https://www.ambev.com/"], "São Paulo", "São Paulo", 1999)])
rec("coke-consolidated",
    S=("0000317540", "Coca-Cola Consolidated, Inc.", "CHARLOTTE", "NC", "DE", "2086", ["COKE"]),
    G=[("Coca-Cola Consolidated, Inc.", "US-DE", "CHARLOTTE", "US-NC", "US")],
    W=[("Q5012919", "Coca-Cola Consolidated", "American Coca-Cola bottler (independent, not a KO subsidiary)",
        ["https://www.cokeconsolidated.com/"], "Charlotte", "North Carolina", 1902),
       ("Q28187", "The Coca-Cola Company", "American multinational beverage corporation",
        ["https://www.coca-colacompany.com/"], "Atlanta", "Georgia", 1892)])
rec("mobileye",
    S=("0001910139", "Mobileye Global Inc.", "JERUSALEM", "L3", "DE", "3714", ["MBLY"]),
    G=[("Mobileye Global Inc.", "US-DE", "JERUSALEM", "IL-JM", "IL"),
       ("Mobileye N.V. (legacy)", "NL", "JERUSALEM", "IL-JM", "IL")],
    W=[("Q1939597", "Mobileye", "Israeli autonomous driving company, Intel subsidiary",
        ["https://www.mobileye.com/"], "Jerusalem", "Jerusalem District", 1999)],
    sec_note="live submissions 2026-12-03: MBLY on CIK 1910139")
rec("arm",
    S=("0001973239", "ARM HOLDINGS PLC /UK", "CAMBRIDGE", "X0", "GB", "3674", ["ARM"]),
    G=[("Arm Limited", "GB", "CAMBRIDGE", "GB-ENG", "GB"),
       ("SoftBank Group Corp.", "JP", "TOKYO", "JP-13", "JP")],
    W=[("Q619182", "Arm Ltd.", "British semiconductor and software design company, SoftBank subsidiary",
        ["https://www.arm.com/"], "Cambridge", "England", 1990)])
rec("maruti",
    G=[("Maruti Suzuki India Limited", "IN", "NEW DELHI", "IN-DL", "IN"),
       ("Suzuki Motor Corporation", "JP", "HAMAMATSU", "JP-22", "JP")],
    W=[("Q947005", "Maruti Suzuki", "Indian automobile manufacturer, Suzuki subsidiary",
        ["https://www.marutisuzuki.com/"], "New Delhi", "Delhi", 1981)])
rec("southern-copper",
    S=("0001001838", "SOUTHERN COPPER CORP/", "PHOENIX", "AZ", "DE", "1020", ["SCCO"]),
    G=[("Southern Copper Corporation", "US-DE", "PHOENIX", "US-AZ", "US"),
       ("Grupo México, S.A.B. de C.V.", "MX", "MEXICO CITY", "MX-CMX", "MX")],
    W=[("Q7569635", "Southern Copper Corporation", "American mining company, Grupo México subsidiary",
        ["https://www.southerncoppercorp.com/"], "Phoenix", "Arizona", 1952)])
rec("tencent-music",
    S=("0001744676", "Tencent Music Entertainment Group", "SHENZHEN", "F3", "KY", "7389", ["TME"]),
    G=[("Tencent Music Entertainment Group", "KY", "SHENZHEN", "CN-44", "CN"),
       ("Tencent Holdings Limited", "KY", "SHENZHEN", "CN-44", "CN")],
    W=[("Q60790902", "Tencent Music", "Chinese online music entertainment platform, Tencent subsidiary",
        ["https://www.tencentmusic.com/"], "Shenzhen", "Guangdong", 2016)])
rec("google",
    G=[("Google LLC", "US-DE", "MOUNTAIN VIEW", "US-CA", "US"),
       ("Alphabet Inc.", "US-DE", "MOUNTAIN VIEW", "US-CA", "US")],
    W=[("Q95", "Google", "American multinational technology company, subsidiary of Alphabet",
        ["https://www.google.com/"], "Mountain View", "California", 1998),
       ("Q20800404", "Alphabet Inc.", "American multinational technology conglomerate",
        ["https://abc.xyz/"], "Mountain View", "California", 2015)])
rec("fresenius-medical",
    S=("0001333141", "Fresenius Medical Care AG", "BAD HOMBURG", "D4", "DE", "3841", ["FMS"]),
    G=[("Fresenius Medical Care AG", "DE", "BAD HOMBURG", "DE-HE", "DE"),
       ("Fresenius SE & Co. KGaA", "DE", "BAD HOMBURG", "DE-HE", "DE")],
    W=[("Q491848", "Fresenius Medical Care", "German healthcare company",
        ["https://www.freseniusmedicalcare.com/"], "Bad Homburg vor der Höhe", "Hesse", 1996)])

# ---------------- split ----------------
rec("abbvie",
    S=("0001551152", "AbbVie Inc.", "NORTH CHICAGO", "IL", "DE", "2834", ["ABBV"]),
    G=[("AbbVie Inc.", "US-DE", "NORTH CHICAGO", "US-IL", "US"),
       ("Abbott Laboratories", "US-IL", "ABBOTT PARK", "US-IL", "US")],
    W=[("Q287875", "AbbVie", "American pharmaceutical company spun off from Abbott",
        ["https://www.abbvie.com/"], "North Chicago", "Illinois", 2013)])
rec("solstice",
    S=("0002064953", "Solstice Advanced Materials Inc.", "MORRIS PLAINS", "NJ", "DE", "2800", ["SOLS"]),
    G=[("Solstice Advanced Materials Inc.", "US-DE", "MORRIS PLAINS", "US-NJ", "US")],
    W=[("CURATED:solstice", "Solstice Advanced Materials", "American specialty chemicals company spun off from Honeywell (Oct 2025)",
        ["https://www.solsticeadvancedmaterials.com/"], "Morris Plains", "New Jersey", 2025)],
    sec_note="live submissions 2026-12-03: SOLS on CIK 2064953")
rec("sandisk",
    S=("0002023554", "Sandisk Corp", "MILPITAS", "CA", "DE", "3572", ["SNDK"]),
    SX=[("0001000180", "SANDISK CORP", [])],
    G=[("Sandisk Corp", "US-DE", "MILPITAS", "US-CA", "US")],
    W=[("Q858439", "SanDisk", "American flash storage company (new Sandisk Corp spun from Western Digital Feb 2025)",
        ["https://www.sandisk.com/"], "Milpitas", "California", 1988)],
    sec_note="live submissions 2026-12-03: SNDK on NEW CIK 2023554; old SanDisk registrant 1000180 (absorbed by WDC 2016) still resolves - stale trap")
rec("qnity",
    S=("0002058873", "Qnity Electronics, Inc.", "WILMINGTON", "DE", "DE", "3674", ["Q"]),
    G=[("Qnity Electronics, Inc.", "US-DE", "WILMINGTON", "US-DE", "US")],
    W=[("CURATED:qnity", "Qnity Electronics", "American electronics materials company spun off from DuPont (Nov 2025)",
        ["https://www.qnity.com/"], "Wilmington", "Delaware", 2025)],
    sec_note="live submissions 2026-12-03: Q on CIK 2058873")
rec("yum-china",
    S=("0001673358", "Yum China Holdings, Inc.", "SHANGHAI", "F4", "DE", "5812", ["YUMC"]),
    G=[("Yum China Holdings, Inc.", "US-DE", "SHANGHAI", "CN-31", "CN"),
       ("Yum! Brands, Inc.", "US-NC", "LOUISVILLE", "US-KY", "US")],
    W=[("Q24942657", "Yum China", "Chinese restaurant company spun off from Yum! Brands",
        ["https://www.yumchina.com/"], "Shanghai", "Shanghai", 2016)])
rec("kenvue",
    S=("0001944048", "Kenvue Inc.", "SUMMIT", "NJ", "DE", "2844", ["KVUE"]),
    G=[("Kenvue Inc.", "US-DE", "SUMMIT", "US-NJ", "US")],
    W=[("Q118131433", "Kenvue", "American consumer health company spun off from Johnson & Johnson",
        ["https://www.kenvue.com/"], "Summit", "New Jersey", 2022)],
    sec_note="live submissions 2026-12-03: KVUE on CIK 1944048 (KMB acquisition announced Nov 2025)")
rec("ferrari",
    S=("0001648416", "Ferrari N.V.", "MARANELLO", "I4", "NL", "3711", ["RACE"]),
    G=[("Ferrari N.V.", "NL", "MARANELLO", "IT-45", "IT")],
    W=[("Q275862", "Ferrari", "Italian luxury sports car manufacturer",
        ["https://www.ferrari.com/"], "Maranello", "Emilia-Romagna", 1947)])
rec("lionsgate",
    S=("0002052959", "Lionsgate Studios Corp.", "VANCOUVER", "A1", "BC", "7812", ["LION"]),
    SX=[("0000929351", "STARZ ENTERTAINMENT CORP /CN/", ["STRZ"])],
    G=[("Lionsgate Studios Corp", "CA-BC", "VANCOUVER", "CA-BC", "CA")],
    W=[("Q203067", "Lionsgate", "Canadian-American entertainment company",
        ["https://www.lionsgate.com/"], "Santa Monica", "California", 1997)],
    sec_note="live submissions 2026-12-03: LION on CIK 2052959 (Vancouver); old LGF registrant 929351 renamed STARZ ENTERTAINMENT CORP, ticker STRZ")
rec("wk-kellogg",
    S=("0001959348", "WK Kellogg Co", "BATTLE CREEK", "MI", "DE", "2040", []),
    G=[("WK Kellogg Co", "US-DE", "BATTLE CREEK", "US-MI", "US")],
    W=[("Q122841319", "WK Kellogg Co", "American cereal company spun off from Kellogg",
        ["https://www.wkkellogg.com/"], "Battle Creek", "Michigan", 2023)],
    sec_note="KLG registrant delisted Sep 2025 (Ferrero acquisition); CIK not live-verified")

# ---------------- rebrand ----------------
rec("rtx",
    S=("0000101829", "RTX Corp", "ARLINGTON", "VA", "DE", "3720", ["RTX"]),
    G=[("RTX Corporation", "US-DE", "ARLINGTON", "US-VA", "US")],
    W=[("Q112090732", "RTX Corporation", "American aerospace and defense company (renamed from Raytheon Technologies 2023)",
        ["https://www.rtx.com/"], "Arlington", "Virginia", 2020)])
rec("slb",
    S=("0000087347", "SLB LIMITED/NV", "HOUSTON", "TX", "CW", "1389", ["SLB"]),
    G=[("SLB", "CW", "HOUSTON", "US-TX", "US")],
    W=[("Q157935", "Schlumberger", "American oilfield services company, renamed SLB 2022",
        ["https://www.slb.com/"], "Houston", "Texas", 1926)])
rec("shell",
    S=("0001306965", "Shell plc", "LONDON", "X0", "GB", "1311", ["SHEL"]),
    G=[("Shell plc", "GB", "LONDON", "GB-LND", "GB")],
    W=[("Q154950", "Shell plc", "British multinational oil and gas company",
        ["https://www.shell.com/"], "London", "England", 1907)])
rec("natwest",
    S=("0000844150", "NatWest Group plc", "EDINBURGH", "X0", "GB", "6029", ["NWG"]),
    G=[("NatWest Group plc", "GB", "EDINBURGH", "GB-SCT", "GB"),
       ("National Westminster Bank Plc", "GB", "LONDON", "GB-LND", "GB")],
    W=[("Q1567299", "NatWest Group", "British banking and insurance holding company (renamed from Royal Bank of Scotland 2020)",
        ["https://www.natwestgroup.com/"], "Edinburgh", "Scotland", 1968)])
rec("elevance",
    S=("0001156039", "Elevance Health, Inc.", "INDIANAPOLIS", "IN", "IN", "6324", ["ELV"]),
    G=[("Elevance Health, Inc.", "US-IN", "INDIANAPOLIS", "US-IN", "US")],
    W=[("Q59096", "Elevance Health", "American health insurance company (renamed from Anthem 2022)",
        ["https://www.elevancehealth.com/"], "Indianapolis", "Indiana", 2004)])
rec("onsemi",
    S=("0001097864", "ON SEMICONDUCTOR CORP", "SCOTTSDALE", "AZ", "DE", "3674", ["ON"]),
    G=[("ON Semiconductor Corporation", "US-DE", "SCOTTSDALE", "US-AZ", "US")],
    W=[("Q329959", "onsemi", "American semiconductor supplier (renamed from ON Semiconductor 2021)",
        ["https://www.onsemi.com/"], "Scottsdale", "Arizona", 1999)])
rec("pdd",
    S=("0001737806", "PDD Holdings Inc.", "DUBLIN", "L2", "KY", "5961", ["PDD"]),
    G=[("PDD Holdings Inc.", "KY", "DUBLIN", "IE-D", "IE")],
    W=[("Q116919553", "PDD Holdings", "Chinese-Irish multinational commerce group (renamed from Pinduoduo 2023)",
        ["https://www.pddholdings.com/"], "Dublin", "Leinster", 2015)])
rec("nebius",
    S=("0001513845", "Nebius Group N.V.", "AMSTERDAM", "P7", "NL", "7370", ["NBIS"]),
    G=[("Nebius Group N.V.", "NL", "AMSTERDAM", "NL-NH", "NL")],
    W=[("Q130294748", "Nebius Group", "Dutch AI infrastructure company (renamed from Yandex N.V. 2024)",
        ["https://nebius.com/"], "Amsterdam", "North Holland", 2024)],
    sec_note="live submissions/tickers 2026-12-03: NBIS on CIK 1513845")
rec("ge",
    S=("0000040545", "GENERAL ELECTRIC CO", "CINCINNATI", "OH", "DE", "3724", ["GE"]),
    G=[("GE Aerospace", "US-DE", "CINCINNATI", "US-OH", "US"),
       ("GE Vernova Inc.", "US-DE", "CAMBRIDGE", "US-MA", "US"),
       ("GE HealthCare Technologies Inc.", "US-DE", "CHICAGO", "US-IL", "US")],
    W=[("Q125408335", "GE Aerospace", "American aerospace manufacturer (renamed from General Electric 2024)",
        ["https://www.geaerospace.com/"], "Cincinnati", "Ohio", 2024),
       ("Q152591", "General Electric", "former American conglomerate (1892-2024)",
        ["https://www.ge.com/"], "Boston", "Massachusetts", 1892)],
    sec_note="live tickers 2026-12-03: CIK 40545 still titled GENERAL ELECTRIC CO - EDGAR name lags the GE Aerospace rename")
rec("mercedes",
    SX=[("0001067318", "DAIMLER AG", ["MBGAF"])],
    G=[("Mercedes-Benz Group AG", "DE", "STUTTGART", "DE-BW", "DE"),
       ("Daimler Truck Holding AG", "DE", "STUTTGART", "DE-BW", "DE")],
    W=[("Q172700", "Mercedes-Benz Group", "German automotive corporation (renamed from Daimler AG 2022)",
        ["https://group.mercedes-benz.com/", "https://www.mercedes-benz.com/"], "Stuttgart", "Baden-Württemberg", 1926)],
    sec_note="live tickers 2026-12-03: CIK 1067318 still titled DAIMLER AG (ticker MBGAF) - registrant name lags the rename")

# ---------------- merged ----------------
rec("vmware",
    S=("0001124610", "VMware, Inc.", "PALO ALTO", "CA", "DE", "7372", []),
    G=[("VMware, Inc. (now VMware LLC)", "US-DE", "PALO ALTO", "US-CA", "US"),
       ("Broadcom Inc.", "US-DE", "PALO ALTO", "US-CA", "US")],
    W=[("Q1009792", "VMware", "American cloud computing and virtualization company, Broadcom subsidiary since Nov 2023",
        ["https://www.vmware.com/"], "Palo Alto", "California", 1998)])
rec("credit-suisse",
    S=("0001159510", "CREDIT SUISSE AG", "ZURICH", "O5", "CH", "6022", []),
    SX=[("0001610520", "UBS Group AG", ["UBS"])],
    G=[("Credit Suisse AG", "CH", "ZURICH", "CH-ZH", "CH"),
       ("UBS Group AG", "CH", "ZURICH", "CH-ZH", "CH")],
    W=[("Q153511", "Credit Suisse", "Swiss investment bank, UBS subsidiary since June 2023",
        ["https://www.credit-suisse.com/"], "Zurich", "Canton of Zurich", 1856)])
rec("activision",
    S=("0000718877", "ACTIVISION BLIZZARD, INC.", "SANTA MONICA", "CA", "DE", "7371", []),
    G=[("Activision Blizzard, Inc.", "US-DE", "SANTA MONICA", "US-CA", "US")],
    W=[("Q273381", "Activision Blizzard", "American video game company, Microsoft subsidiary since Oct 2023",
        ["https://www.activision.com/", "https://www.activisionblizzard.com/"], "Santa Monica", "California", 2008)])
rec("us-steel",
    S=("0001163302", "United States Steel Corporation", "PITTSBURGH", "PA", "DE", "3312", []),
    G=[("United States Steel Corporation", "US-DE", "PITTSBURGH", "US-PA", "US"),
       ("Nippon Steel Corporation", "JP", "TOKYO", "JP-13", "JP")],
    W=[("Q794366", "United States Steel Corporation", "American steel producer, Nippon Steel subsidiary since June 2025",
        ["https://www.uss.com/"], "Pittsburgh", "Pennsylvania", 1901)])
rec("kellanova",
    S=("0000055067", "KELLANOVA", "CHICAGO", "IL", "DE", "2040", []),
    G=[("Kellanova", "US-DE", "CHICAGO", "US-IL", "US"),
       ("WK Kellogg Co", "US-DE", "BATTLE CREEK", "US-MI", "US")],
    W=[("Q118745156", "Kellanova", "American snack food company (renamed from Kellogg Company 2023; acquired by Mars Aug 2025)",
        ["https://www.kellanova.com/"], "Chicago", "Illinois", 2023)])
rec("splunk",
    S=("0001353283", "Splunk Inc.", "SAN FRANCISCO", "CA", "DE", "7372", []),
    G=[("Splunk Inc.", "US-DE", "SAN FRANCISCO", "US-CA", "US"),
       ("Cisco Systems, Inc.", "US-CA", "SAN JOSE", "US-CA", "US")],
    W=[("Q7579763", "Splunk", "American software company, Cisco subsidiary since March 2024",
        ["https://www.splunk.com/"], "San Francisco", "California", 2003)])
rec("juniper",
    S=("0001043604", "Juniper Networks, Inc.", "SUNNYVALE", "CA", "DE", "3576", []),
    G=[("Juniper Networks, Inc.", "US-DE", "SUNNYVALE", "US-CA", "US"),
       ("Hewlett Packard Enterprise Company", "US-DE", "SPRING", "US-TX", "US")],
    W=[("Q1687684", "Juniper Networks", "American networking company, HPE subsidiary since July 2025",
        ["https://www.juniper.net/"], "Sunnyvale", "California", 1996)])
rec("hashicorp",
    S=("0001720671", "HashiCorp, Inc.", "SAN FRANCISCO", "CA", "DE", "7372", []),
    G=[("HashiCorp, Inc.", "US-DE", "SAN FRANCISCO", "US-CA", "US"),
       ("International Business Machines Corporation", "US-NY", "ARMONK", "US-NY", "US")],
    W=[("Q60790947", "HashiCorp", "American software company, IBM subsidiary since February 2025",
        ["https://www.hashicorp.com/"], "San Francisco", "California", 2012)])
rec("bedbath",
    S=("0001130713", "BED BATH & BEYOND, INC.", "MURRAY", "UT", "DE", "5961", ["BBBY", "BBBY-WT"]),
    SX=[("0000886158", "20230930-DK-Butterfly-1, Inc.", [])],
    G=[("Bed Bath & Beyond, Inc. (formerly Overstock.com)", "US-DE", "MURRAY", "US-UT", "US")],
    W=[("Q7113697", "Bed Bath & Beyond", "American retailer (current registrant is ex-Overstock renamed twice; original BBB Inc liquidated 2023)",
        ["https://www.bedbathandbeyond.com/"], "Salt Lake City", "Utah", 1999)],
    sec_note="live EDGAR search 2026-12-03: current registrant 1130713 'BED BATH & BEYOND, INC.' (BBBY/BBBY-WT, Murray UT) is the former Overstock.com; original retailer registrant 886158 renamed '20230930-DK-Butterfly-1, Inc.' after bankruptcy")

# ---------------- domain_collision ----------------
rec("facebook",
    S=("0001326801", "Meta Platforms, Inc.", "MENLO PARK", "CA", "DE", "7370", ["META"]),
    G=[("Meta Platforms, Inc.", "US-DE", "MENLO PARK", "US-CA", "US")],
    W=[("Q380", "Facebook", "American social networking service, owned by Meta Platforms",
        ["https://www.facebook.com/"], "Menlo Park", "California", 2004),
       ("Q64359943", "Meta Platforms", "American multinational technology company",
        ["https://about.meta.com/"], "Menlo Park", "California", 2004)])
rec("toast",
    S=("0001650164", "Toast, Inc.", "BOSTON", "MA", "DE", "7372", ["TOST"]),
    G=[("Toast, Inc.", "US-DE", "BOSTON", "US-MA", "US")],
    W=[("Q97159885", "Toast, Inc.", "American restaurant technology company",
        ["https://pos.toasttab.com/", "https://www.toasttab.com/"], "Boston", "Massachusetts", 2012)])
rec("softbank-corp",
    SX=[("0001065521", "SOFTBANK GROUP CORP.", ["SFTBF"])],
    G=[("SoftBank Corp.", "JP", "TOKYO", "JP-13", "JP"),
       ("SoftBank Group Corp.", "JP", "TOKYO", "JP-13", "JP")],
    W=[("Q1065389", "SoftBank Corp.", "Japanese telecommunications company, listed subsidiary of SoftBank Group",
        ["https://www.softbank.jp/", "https://www.softbank.com/", "https://tm.softbank.co.jp/"], "Tokyo", "Tokyo", 2006),
       ("Q1062519", "SoftBank Group", "Japanese multinational investment holding company",
        ["https://group.softbank/"], "Tokyo", "Tokyo", 1981)],
    sec_note="live tickers 2026-12-03: EDGAR registrant for 'SoftBank' is the GROUP (1065521 SFTBF) - the parent, not the telecom sub")
rec("hartford",
    S=("0000874766", "HARTFORD INSURANCE GROUP, INC.", "HARTFORD", "CT", "DE", "6331", ["HIG"]),
    G=[("The Hartford Insurance Group, Inc.", "US-DE", "HARTFORD", "US-CT", "US")],
    W=[("Q1620391", "The Hartford", "American investment and insurance company",
        ["https://www.thehartford.com/"], "Hartford", "Connecticut", 1810)])

# ---------------- abbreviation ----------------
rec("rbc",
    S=("0001000275", "ROYAL BANK OF CANADA", "TORONTO", "A6", "CA", "6029", ["RY"]),
    G=[("Royal Bank of Canada", "CA", "TORONTO", "CA-ON", "CA")],
    W=[("Q1282620", "Royal Bank of Canada", "Canadian multinational financial services company",
        ["https://www.rbc.com/"], "Toronto", "Ontario", 1864)])
rec("att",
    S=("0000732717", "AT&T INC.", "DALLAS", "TX", "DE", "4813", ["T"]),
    G=[("AT&T Inc.", "US-DE", "DALLAS", "US-TX", "US")],
    W=[("Q50845", "AT&T", "American multinational telecommunications company",
        ["https://www.att.com/"], "Dallas", "Texas", 1983)])
rec("bp",
    S=("0000313807", "BP PLC", "LONDON", "X0", "GB", "1311", ["BP"]),
    G=[("BP p.l.c.", "GB", "LONDON", "GB-LND", "GB")],
    W=[("Q152057", "BP", "British multinational oil and gas company",
        ["https://www.bp.com/"], "London", "England", 1909)])
rec("ubs",
    S=("0001610520", "UBS Group AG", "ZURICH", "O5", "CH", "6029", ["UBS"]),
    G=[("UBS Group AG", "CH", "ZURICH", "CH-ZH", "CH"),
       ("UBS AG", "CH", "ZURICH", "CH-ZH", "CH")],
    W=[("Q176211", "UBS", "Swiss multinational investment bank",
        ["https://www.ubs.com/"], "Zurich", "Canton of Zurich", 1998)])
rec("gm",
    S=("0001467858", "General Motors Co", "DETROIT", "MI", "DE", "3711", ["GM"]),
    G=[("General Motors Company", "US-DE", "DETROIT", "US-MI", "US")],
    W=[("Q81965", "General Motors", "American multinational automotive company",
        ["https://www.gm.com/"], "Detroit", "Michigan", 1908)])


CUR = "hand-authored from {src} on 2026-12-03{extra}; replace by running public_snapshot_collector"

snap = {"sec": {}, "gleif": {}, "wikidata": {}}
rows = json.loads((Path(__file__).parent / "apps/api/data/heldout_eval_set.json").read_text())["rows"]
for r in rows:
    d = DATA.get(r["id"])
    if d is None:
        raise SystemExit(f"missing curated record for {r['id']}")
    name = r["input_name"]
    if d["S"] or d["SX"]:
        cands = []
        chosen = None
        if d["S"]:
            cik, nm, city, st, inc, sic, tick = d["S"]
            chosen = {"cik": cik, "name": nm, "hq_city": city.title(), "hq_state": st,
                      "website": None, "state_of_incorporation": inc, "sic": sic,
                      "tickers": tick, "latest_filing_date": None}
            cands.append({"cik": cik, "name": nm, "tickers": tick})
        for cik, nm, tick in d["SX"]:
            cands.append({"cik": cik, "name": nm, "tickers": tick})
        snap["sec"][name] = {
            "_curation": CUR.format(src="SEC EDGAR" + (" (" + d["sec_note"] + ")" if d["sec_note"] else ""),
                                    extra=""),
            "chosen": chosen, "candidates": cands}
    if d["G"]:
        snap["gleif"][name] = {
            "_curation": CUR.format(src="GLEIF public record structure",
                                    extra=" (" + d["gleif_note"] + ")" if d["gleif_note"] else "") +
                                    "; legal name + jurisdiction + HQ asserted from public record; lei is a CURATED placeholder (LEI not observed live), last_update not recorded",
            "candidates": [{"lei": f"CURATED:{r['id']}-lei-{i}", "name": nm, "status": "ACTIVE", "jurisdiction": j,
                            "last_update": None,
                            "hq": {"city": c, "region": rg, "country": co, "addressLines": []}}
                           for i, (nm, j, c, rg, co) in enumerate(d["G"])],
            "chosen": None}
    if d["W"]:
        snap["wikidata"][name] = {
            "_curation": CUR.format(src="Wikidata", extra=" (" + d["wd_note"] + ")" if d["wd_note"] else ""),
            "details": [{"id": q, "label": lb, "desc": ds,
                         "website": sites[0] if sites else None, "websites": sites,
                         "hq_city": c, "hq_state": s2, "founded_year": y}
                        for q, lb, ds, sites, c, s2, y in d["W"]],
            "chosen": None}

out = Path(__file__).parent / "apps/api/data/heldout_snapshot_20261203.json"
out.write_text(json.dumps(snap, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
meta = {
    "collected_from": "data/heldout_eval_set.json",
    "snapshot": out.name,
    "rows": len(rows),
    "api_calls": 0,
    "api_calls_note": "hand-curated; no bulk collector run; SEC names/HQ verified against EDGAR tickers+submissions on 2026-12-03 for the rows noted in _curation",
    "endpoints": ["https://www.sec.gov/files/company_tickers.json (verified live)",
                  "https://data.sec.gov/submissions/CIK*.json (verified live for a subset)",
                  "https://www.wikidata.org/w/api.php (verified live for a subset)"],
    "note": "hand-curated snapshot of free public registry data; evals replay this file offline",
    "licences": {"sec": "US government public data (sec.gov terms)",
                 "gleif": "GLEIF public data (api.gleif.org terms)",
                 "wikidata": "CC0 1.0"},
}
out.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
print(f"snapshot rows: sec={len(snap['sec'])} gleif={len(snap['gleif'])} wikidata={len(snap['wikidata'])}")
