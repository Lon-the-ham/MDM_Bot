import sqlite3

from cogs.utils.utl_simple import SimpleUtils as utl_s

# INSTANCE REGISTRY: application id and instance number (bot_instance in .env) of every instance, in botsettings.db (bot_settings, name 'app id')
# each instance registers only itself, so an instance doesn't necessarily know the others (see utl_activity)
# an instance's own number is always bot.bot_instance (.env), the registry is for knowing the other instances



class AdministrationUtils():

    def registered_apps() -> list[tuple[int, int]]:
        """(instance number, application id) of all registered instances, ordered by number"""
        try:
            con  = sqlite3.connect('databases/botsettings.db')
            rows = con.cursor().execute("SELECT num, value FROM bot_settings WHERE name = ?", ("app id",)).fetchall()
            con.close()
        except Exception as e:
            utl_s.debug(f"Error while reading registered applications: {e}")
            return []
        return sorted((utl_s.force_integer(num), utl_s.force_integer(app_id)) for num, app_id in rows)



    def app_ids() -> list[int]:
        """application ids of all registered instances"""
        return [app_id for _, app_id in AdministrationUtils.registered_apps()]



    def find_application_by_index(instance_number: int) -> tuple[bool, int]:
        """(whether the instance number is registered, its application id)"""
        for num, app_id in AdministrationUtils.registered_apps():
            if num == instance_number:
                return True, app_id
        return False, None



    def register_application(bot) -> None:
        """saves this instance's application id with its bot_instance number (.env)
        the number in .env counts (the instance itself always uses bot.bot_instance), the registry follows it:
        an old entry of this application (changed number) or another application with this number (e.g. a replaced bot account) is replaced"""
        if bot.bot_instance < 1:
            utl_s.debug("> Warning: bot_instance in .env is missing or not a positive number, this instance can't be switched on")
            return
        registered = AdministrationUtils.registered_apps()
        if (bot.bot_instance, bot.application_id) in registered:
            return
        for num, app_id in registered:
            if num == bot.bot_instance and app_id != bot.application_id:
                utl_s.debug(f"> Warning: application {app_id} was registered as instance {num}, replaced by this one (if both run, check bot_instance in their .env files)")
        con = sqlite3.connect('databases/botsettings.db')
        cur = con.cursor()
        cur.execute("DELETE FROM bot_settings WHERE name = ? AND (num = ? OR value = ?)", ("app id", bot.bot_instance, str(bot.application_id)))
        cur.execute("INSERT INTO bot_settings VALUES (?, ?, ?, ?)", ("app id", bot.bot_instance, str(bot.application_id), ""))
        con.commit()
        con.close()
        utl_s.debug(f"> registered this application as instance {bot.bot_instance}")
