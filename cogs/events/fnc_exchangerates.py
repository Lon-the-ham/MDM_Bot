import asyncio
import os
import requests
import sqlite3

from datetime import datetime, timezone

from cogs.utils.utl_defaults import BROWSER_HEADERS
from cogs.utils.utl_general  import GeneralUtils as utl_g
from cogs.utils.utl_simple   import SimpleUtils  as utl_s
from cogs.utils.utl_time     import DAY

try:
    from bs4 import BeautifulSoup
    bs4_enabled = True
except ImportError:
    bs4_enabled = False



# [code, currency name, country]
CURRENCY_NAMES = [["AED","UAE Dirham","United Arab Emirates"],["AFN","Afghan Afghani","Afghanistan"],["ALL","Albanian Lek","Albania"],["AMD","Armenian Dram","Armenia"],["ANG","Netherlands Antillian Guilder","Netherlands Antilles"],["AOA","Angolan Kwanza","Angola"],["ARS","Argentine Peso","Argentina"],["AUD","Australian Dollar","Australia"],["AWG","Aruban Florin","Aruba"],["AZN","Azerbaijani Manat","Azerbaijan"],["BAM","Bosnia and Herzegovina Mark","Bosnia and Herzegovina"],["BBD","Barbados Dollar","Barbados"],["BDT","Bangladeshi Taka","Bangladesh"],["BGN","Bulgarian Lev","Bulgaria"],["BHD","Bahraini Dinar","Bahrain"],["BIF","Burundian Franc","Burundi"],["BMD","Bermudian Dollar","Bermuda"],["BND","Brunei Dollar","Brunei"],["BOB","Bolivian Boliviano","Bolivia"],["BRL","Brazilian Real","Brazil"],["BSD","Bahamian Dollar","Bahamas"],["BTN","Bhutanese Ngultrum","Bhutan"],["BWP","Botswana Pula","Botswana"],["BYN","Belarusian Ruble","Belarus"],["BZD","Belize Dollar","Belize"],["CAD","Canadian Dollar","Canada"],["CDF","Congolese Franc","Democratic Republic of the Congo"],["CHF","Swiss Franc","Switzerland"],["CLP","Chilean Peso","Chile"],["CNY","Chinese Renminbi","China"],["COP","Colombian Peso","Colombia"],["CRC","Costa Rican Colon","Costa Rica"],["CUP","Cuban Peso","Cuba"],["CVE","Cape Verdean Escudo","Cape Verde"],["CZK","Czech Koruna","Czech Republic"],["DJF","Djiboutian Franc","Djibouti"],["DKK","Danish Krone","Denmark"],["DOP","Dominican Peso","Dominican Republic"],["DZD","Algerian Dinar","Algeria"],["EGP","Egyptian Pound","Egypt"],["ERN","Eritrean Nakfa","Eritrea"],["ETB","Ethiopian Birr","Ethiopia"],["EUR","Euro","European Union"],["FJD","Fiji Dollar","Fiji"],["FKP","Falkland Islands Pound","Falkland Islands"],["FOK","Faroese Króna","Faroe Islands"],["GBP","Pound Sterling","United Kingdom"],["GEL","Georgian Lari","Georgia"],["GGP","Guernsey Pound","Guernsey"],["GHS","Ghanaian Cedi","Ghana"],["GIP","Gibraltar Pound","Gibraltar"],["GMD","Gambian Dalasi","The Gambia"],["GNF","Guinean Franc","Guinea"],["GTQ","Guatemalan Quetzal","Guatemala"],["GYD","Guyanese Dollar","Guyana"],["HKD","Hong Kong Dollar","Hong Kong"],["HNL","Honduran Lempira","Honduras"],["HRK","Croatian Kuna","Croatia"],["HTG","Haitian Gourde","Haiti"],["HUF","Hungarian Forint","Hungary"],["IDR","Indonesian Rupiah","Indonesia"],["ILS","Israeli New Shekel","Israel"],["IMP","Manx Pound","Isle of Man"],["INR","Indian Rupee","India"],["IQD","Iraqi Dinar","Iraq"],["IRR","Iranian Rial","Iran"],["ISK","Icelandic Króna","Iceland"],["JEP","Jersey Pound","Jersey"],["JMD","Jamaican Dollar","Jamaica"],["JOD","Jordanian Dinar","Jordan"],["JPY","Japanese Yen","Japan"],["KES","Kenyan Shilling","Kenya"],["KGS","Kyrgyzstani Som","Kyrgyzstan"],["KHR","Cambodian Riel","Cambodia"],["KID","Kiribati Dollar","Kiribati"],["KMF","Comorian Franc","Comoros"],["KRW","South Korean Won","South Korea"],["KWD","Kuwaiti Dinar","Kuwait"],["KYD","Cayman Islands Dollar","Cayman Islands"],["KZT","Kazakhstani Tenge","Kazakhstan"],["LAK","Lao Kip","Laos"],["LBP","Lebanese Pound","Lebanon"],["LKR","Sri Lanka Rupee","Sri Lanka"],["LRD","Liberian Dollar","Liberia"],["LSL","Lesotho Loti","Lesotho"],["LYD","Libyan Dinar","Libya"],["MAD","Moroccan Dirham","Morocco"],["MDL","Moldovan Leu","Moldova"],["MGA","Malagasy Ariary","Madagascar"],["MKD","Macedonian Denar","North Macedonia"],["MMK","Burmese Kyat","Myanmar"],["MNT","Mongolian Tögrög","Mongolia"],["MOP","Macanese Pataca","Macau"],["MRU","Mauritanian Ouguiya","Mauritania"],["MUR","Mauritian Rupee","Mauritius"],["MVR","Maldivian Rufiyaa","Maldives"],["MWK","Malawian Kwacha","Malawi"],["MXN","Mexican Peso","Mexico"],["MYR","Malaysian Ringgit","Malaysia"],["MZN","Mozambican Metical","Mozambique"],["NAD","Namibian Dollar","Namibia"],["NGN","Nigerian Naira","Nigeria"],["NIO","Nicaraguan Córdoba","Nicaragua"],["NOK","Norwegian Krone","Norway"],["NPR","Nepalese Rupee","Nepal"],["NZD","New Zealand Dollar","New Zealand"],["OMR","Omani Rial","Oman"],["PAB","Panamanian Balboa","Panama"],["PEN","Peruvian Sol","Peru"],["PGK","Papua New Guinean Kina","Papua New Guinea"],["PHP","Philippine Peso","Philippines"],["PKR","Pakistani Rupee","Pakistan"],["PLN","Polish Złoty","Poland"],["PYG","Paraguayan Guaraní","Paraguay"],["QAR","Qatari Riyal","Qatar"],["RON","Romanian Leu","Romania"],["RSD","Serbian Dinar","Serbia"],["RUB","Russian Ruble","Russia"],["RWF","Rwandan Franc","Rwanda"],["SAR","Saudi Riyal","Saudi Arabia"],["SBD","Solomon Islands Dollar","Solomon Islands"],["SCR","Seychellois Rupee","Seychelles"],["SDG","Sudanese Pound","Sudan"],["SEK","Swedish Krona","Sweden"],["SGD","Singapore Dollar","Singapore"],["SHP","Saint Helena Pound","Saint Helena"],["SLL","Old Sierra Leonean Leone","Sierra Leone"],["SLE","Sierra Leonean Leone","Sierra Leone"],["SOS","Somali Shilling","Somalia"],["SRD","Surinamese Dollar","Suriname"],["SSP","South Sudanese Pound","South Sudan"],["STN","São Tomé and Príncipe Dobra","São Tomé and Príncipe"],["SYP","Syrian Pound","Syria"],["SZL","Eswatini Lilangeni","Eswatini"],["THB","Thai Baht","Thailand"],["TJS","Tajikistani Somoni","Tajikistan"],["TMT","Turkmenistan Manat","Turkmenistan"],["TND","Tunisian Dinar","Tunisia"],["TOP","Tongan Pa'anga","Tonga"],["TRY","Turkish Lira","Turkey"],["TTD","Trinidad and Tobago Dollar","Trinidad and Tobago"],["TVD","Tuvaluan Dollar","Tuvalu"],["TWD","New Taiwan Dollar","Taiwan"],["TZS","Tanzanian Shilling","Tanzania"],["UAH","Ukrainian Hryvnia","Ukraine"],["UGX","Ugandan Shilling","Uganda"],["USD","United States Dollar","United States"],["UYU","Uruguayan Peso","Uruguay"],["UZS","Uzbekistani So'm","Uzbekistan"],["VES","Venezuelan Bolívar Soberano","Venezuela"],["VND","Vietnamese Đồng","Vietnam"],["VUV","Vanuatu Vatu","Vanuatu"],["WST","Samoan Tālā","Samoa"],["XAF","Central African CFA Franc","CEMAC"],["XCD","East Caribbean Dollar","Organisation of Eastern Caribbean States"],["XDR","Special Drawing Rights","International Monetary Fund"],["XOF","West African CFA franc","CFA"],["XPF","CFP Franc","Collectivités d'Outre-Mer"],["YER","Yemeni Rial","Yemen"],["ZAR","South African Rand","South Africa"],["ZMW","Zambian Kwacha","Zambia"],["ZWL","Zimbabwean Dollar","Zimbabwe"]]

# currencies that can be web scraped without API key: [code, currency name, country, name on x-rates.com]
SCRAPE_CURRENCIES = [
    ["EUR", "Euro", "European Union", "Euro"],
    ["GBP", "Pound Sterling", "United Kingdom", "British Pound"],
    ["JPY", "Japanese Yen", "Japan", "Japanese Yen"],
    ["KRW", "South Korean Won", "South Korea", "South Korean Won"],
    ["TWD", "New Taiwan Dollar", "Taiwan", "Taiwan New Dollar"],
    ["CAD", "Canadian Dollar", "Canada", "Canadian Dollar"],
    ["CHF", "Swiss Franc", "Switzerland", "Swiss Franc"],
    ["CNY", "Chinese Renminbi", "China", "Chinese Yuan Renminbi"],
    ["AUD", "Australian Dollar", "Australia", "Australian Dollar"],
    ["INR", "Indian Rupee", "India", "Indian Rupee"],
    ["SEK", "Swedish Krona", "Sweden", "Swedish Krona"],
    ["DKK", "Danish Krone", "Denmark", "Danish Krone"],
    ["NOK", "Norwegian Krone", "Norway", "Norwegian Krone"],
    ["RUB", "Russian Ruble", "Russia", "Russian Ruble"],
    ["TRY", "Turkish Lira", "Turkey", "Turkish Lira"],
]



class ExchangeRateFunctions():

    def connect():
        conI = sqlite3.connect('databases/info.db')
        return conI, conI.cursor()



    def save_rate(curI, known_currencies: list[str], code: str, value: str, name: str, country: str, update_time: str, update_timestamp: int = None) -> None:
        """updates the rate of a known currency or inserts a new one
        update_timestamp None (web scrape): the saved timestamp is kept, new entries get 0"""
        if code not in known_currencies:
            curI.execute("INSERT INTO exchangerates_USD VALUES (?, ?, ?, ?, ?, ?)", (code, str(value), name, country, update_time, update_timestamp or 0))
        elif update_timestamp is None:
            curI.execute("UPDATE exchangerates_USD SET value = ?, last_updated = ? WHERE code = ?", (str(value), update_time, code))
        else:
            curI.execute("UPDATE exchangerates_USD SET value = ?, last_updated = ?, utc_timestamp = ? WHERE code = ?", (str(value), update_time, update_timestamp, code))



    async def update() -> tuple[str, bool]:
        """updates exchange rates via ExchangeRate-API, or via web scrape if no API key is provided
        returns message and success flag"""
        api_key = os.getenv("exchangerate_key")

        if api_key is None or api_key.strip() in ["", "-"]:
            return await ExchangeRateFunctions.scrape()

        return await ExchangeRateFunctions.update_via_api(api_key.strip())



    async def update_via_api(api_key: str) -> tuple[str, bool]:
        await asyncio.sleep(5) # leeway in case ExchangeRate-API had a few seconds of delay

        conI, curI = ExchangeRateFunctions.connect()
        now = utl_s.utcnow()

        # recently updated already?
        latest = curI.execute("SELECT last_updated, MAX(utc_timestamp) FROM exchangerates_USD").fetchone()
        if latest is not None and utl_s.force_integer(latest[1]) + DAY > now:
            return f"ExchangeRate database was updated recently enough ({latest[0]}).", True # nothing to do, no error

        # fetch
        try:
            response = await asyncio.to_thread(requests.get, f'https://v6.exchangerate-api.com/v6/{api_key}/latest/USD', timeout=20)
            data     = response.json()
            if str(data["result"]).lower() != "success":
                return "Error with fetched data from ExchangeRate-API.", False
        except Exception as e:
            utl_s.debug("Error while trying to connect to ExchangeRate-API:", e)
            return "Error while trying to connect to ExchangeRate-API.", False

        # save
        try:
            update_time      = str(data['time_last_update_utc'])
            update_timestamp = utl_s.force_integer(data['time_last_update_unix'])
            rates            = data['conversion_rates']
            known_currencies = [item[0] for item in curI.execute("SELECT code FROM exchangerates_USD").fetchall()]
            names            = {item[0].upper(): item for item in CURRENCY_NAMES}

            for code, value in rates.items():
                if code not in known_currencies and code.upper() not in names:
                    utl_s.debug(f"Warning: empty name and country passed to database. Issue with currency {code.upper()}.")
                _, name, country = names.get(code.upper(), [code, "", ""])
                ExchangeRateFunctions.save_rate(curI, known_currencies, code, value, name, country, update_time, update_timestamp)
            conI.commit()
        except Exception as e:
            return f"Error while trying to insert ExchangeRate data into database:\n{e}", False

        return f"Updated currency exchange rates {utl_g.emoji('note')}.\nData from {update_time}.", True



    async def scrape() -> tuple[str, bool]:
        """without ExchangeRate API key this gives rudimentary support for currency conversion"""
        if not bs4_enabled:
            return "No ExchangeRate API key provided and BeautifulSoup is not installed for the web scrape fallback.", False

        conI, curI = ExchangeRateFunctions.connect()
        known_currencies = [item[0] for item in curI.execute("SELECT code FROM exchangerates_USD").fetchall()]

        if len(known_currencies) > len(SCRAPE_CURRENCIES) + 1:
            return "ExchangeRate API seems to have been used in the past. WebScraping not performed to not mess with data.\n(If you want to perform the webscrape anyway, host needs to empty the exchangerates_USD table in databases/info.db first.)", False

        # fetch
        rates = {}
        try:
            response = await asyncio.to_thread(requests.get, "https://www.x-rates.com/table/?from=USD&amount=1", headers=BROWSER_HEADERS, timeout=20)
            soup     = BeautifulSoup(response.text, "html.parser")
            webnames = {item[3]: item[0] for item in SCRAPE_CURRENCIES}

            for td in soup.find_all('td'):
                try:
                    if td.contents[0] in webnames:
                        rates[webnames[td.contents[0]]] = str(td.findNext('td').find('a').contents[0])
                except Exception:
                    pass
        except Exception as e:
            utl_s.debug("Error while trying to scrape x-rates web page:", e)
            return "Error while trying to scrape x-rates web page.", False

        # save
        update_time = f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC (webscraped)"
        counter     = 0
        try:
            ExchangeRateFunctions.save_rate(curI, known_currencies, "USD", "1", "United States Dollar", "United States", update_time)

            for code, name, country, webname in SCRAPE_CURRENCIES:
                value = rates.get(code, "")
                try:
                    float(value)
                except ValueError:
                    continue
                counter += 1
                ExchangeRateFunctions.save_rate(curI, known_currencies, code, value, name, country, update_time)
            conI.commit()
        except Exception as e:
            utl_s.debug(e)
            return "Error while trying to insert ExchangeRate data into database.", False

        if counter > 0:
            return f"Successfully updated {counter} entries in exchangerate database via web scrape.", True
        return "Could not update any entries in exchangerate database via web scrape.", False
