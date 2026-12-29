from cogs.music.external.utl_metallum import MetallumUtils as utl_ma
from cogs.utils.utl_simple            import SimpleUtils   as utl_s
try:
    from bs4 import BeautifulSoup
    bs4_enabled = True
except ImportError:
    bs4_enabled = False

# METAL ARCHIVES PAGES: search results, band page, line-up, discography and similar artists as data (the saved data is in utl_metallum)

MA_DEFAULT_PIC = "https://i.imgur.com/LzLSFCG.png"



class MetallumPageUtils():

    def ma_parse_search(items: list) -> list[dict]:
        """band dicts (link, name, akas, genre, country) from the search json"""
        bands = []
        for item in items:
            try:
                soup = BeautifulSoup(str(item[0]), "html.parser")
                a    = soup.find('a', href=True)
                text = soup.get_text()
                akas = []
                if "a.k.a." in text:
                    akas = [x.strip() for x in text.split("a.k.a.", 1)[1].split(")", 1)[0].split(",") if x.strip()]
                bands.append({"link": a['href'], "name": a.text.strip(), "akas": akas, "genre": str(item[1]).strip(), "country": str(item[2]).strip()})
            except Exception as e:
                utl_s.debug(f"Error while parsing MA search result: {e}")
        return bands



    def ma_parse_band_page(html_text: str, band: dict) -> dict:
        soup = BeautifulSoup(html_text, "html.parser")

        def field(label: str) -> str:
            try:
                dt = soup.find("dt", string=label)
                return dt.find_next("dd").get_text(" ", strip=True) or "?"
            except Exception:
                return "?"

        info = {"country": field("Country of origin:"), "location": field("Location:"), "status": field("Status:"), "formed": field("Formed in:"),
                "genre": field("Genre:"), "themes": field("Themes:") if soup.find("dt", string="Themes:") else field("Lyrical themes:"),
                "label": field("Current label:") if soup.find("dt", string="Current label:") else field("Last label:"), "years": field("Years active:")}

        h1 = soup.find("h1", class_="band_name")
        info["name"] = h1.get_text(strip=True) if h1 else band["name"]

        band_id = band["link"].rstrip("/").split("/")[-1]
        if not band_id.isdecimal():
            band_id = ""
            for script in soup.find_all("script"):
                text = script.get_text()
                if "var bandId = " in text:
                    band_id = text.split("var bandId = ", 1)[1].split(";", 1)[0].strip().strip('"')
                    break
        info["id"] = band_id

        picture = ""
        for anchor_id in ["photo", "logo"]:
            a = soup.find("a", id=anchor_id, href=True)
            if a is not None:
                picture = a["href"]
                break
        info["photo"]   = picture # (saved as it is; "picture" is what the pages show, see ma_picture)
        info["picture"] = picture or MA_DEFAULT_PIC

        # members
        lineup = soup.find("div", id="band_tab_members_current")
        if "Current lineup" in html_text:
            info["lineup_status"] = "Current "
        elif "Last known lineup" in html_text:
            info["lineup_status"] = "Last known "
        else:
            info["lineup_status"] = ""
        members = []
        if lineup is not None:
            for tr in lineup.find_all("tr"):
                classes = tr.get("class") or []
                tds     = tr.find_all("td")
                if "lineupRow" in classes and tds:
                    name = tds[0].get_text(" ", strip=True)
                    role = tds[1].get_text(" ", strip=True) if len(tds) > 1 else "?"
                    members.append([name, role, ""])
                elif "lineupBandsRow" in classes and members:
                    members[-1][2] = ', '.join(a.get_text(strip=True) for a in tr.find_all("a"))
        info["members"] = members
        info["lineup"]  = MetallumPageUtils.ma_parse_lineup(soup, info["lineup_status"])
        return info



    def ma_parse_lineup(soup, status: str = "") -> dict:
        """the complete lineup of a band page (saved for -ma and the member timeline): {'status', 'members': [{'name', 'id' (MA artist ID), 'section'
        ('current', 'past', 'current (live)', 'past (live)', 'last known', ...), 'roles' (the row's text), 'see_also', 'stints' (see utl_metallum.role_stints)}]}
        from the 'Complete lineup' tab, without it (bands without past members) from the current, past and live tabs"""
        complete = soup.find("div", id="band_tab_members_all")
        sources  = [(complete, "current")] if complete is not None else \
                   [(soup.find("div", id=f"band_tab_members_{tab}"), section) for tab, section in [("current", "current"), ("past", "past"), ("live", "current (live)")]]
        members  = []
        for div, section in sources:
            if div is None:
                continue
            for tr in div.find_all("tr"):
                classes = tr.get("class") or []
                tds     = tr.find_all("td")
                if "lineupHeaders" in classes:
                    section = ' '.join(tr.get_text(" ", strip=True).lower().split()) or section
                elif "lineupRow" in classes and tds:
                    a     = tds[0].find("a", href=True)
                    roles = tds[1].get_text(" ", strip=True) if len(tds) > 1 else ""
                    members.append({"name": (a or tds[0]).get_text(" ", strip=True), "id": utl_ma.link_id(a["href"], "artists") if a else None, "section": section,
                                    "roles": roles, "see_also": "", "stints": utl_ma.role_stints(roles, "live" in section)})
                elif "lineupBandsRow" in classes and members:
                    members[-1]["see_also"] = ', '.join(x.get_text(strip=True) for x in tr.find_all("a"))
        return {"status": status, "members": members}



    def ma_parse_discography(html_text: str) -> list[dict]:
        soup = BeautifulSoup(html_text, "html.parser")
        releases = []
        for tr in soup.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) < 3:
                continue
            a = tds[0].find("a", href=True)
            releases.append({"name": tds[0].get_text(strip=True), "link": a["href"] if a else "", "type": tds[1].get_text(strip=True), "year": tds[2].get_text(strip=True),
                             "reviews": tds[3].get_text(" ", strip=True) if len(tds) > 3 else ""})
        return releases



    def ma_parse_similar(html_text: str) -> list[dict]:
        soup = BeautifulSoup(html_text, "html.parser")
        similar = []
        for tr in soup.find_all("tr", id=True):
            tds = tr.find_all("td")
            a   = tr.find("a", href=True)
            if len(tds) < 3 or a is None:
                continue
            similar.append({"name": tds[0].get_text(strip=True), "country": tds[1].get_text(strip=True), "genre": tds[2].get_text(strip=True),
                            "score": tds[3].get_text(strip=True) if len(tds) > 3 else "", "link": a["href"], "ma_id": utl_ma.link_id(a["href"], "bands")})
        return similar
