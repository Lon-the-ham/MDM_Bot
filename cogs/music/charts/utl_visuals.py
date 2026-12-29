# GRAPHICS GENERATION LOCK: only one bar chart race per service at a time, as it is heavy on CPU and memory (image charts are deliberately not locked)
# kept in memory, so a crash or reboot can't leave it blocked

# COLOURS of the drawn images
BLACK    = (0, 0, 0)          # background, WHITE and GREY are the texts on it
WHITE    = (255, 255, 255)
GREY     = (165, 168, 176)
SURFACE  = (0x19, 0x19, 0x19) # dark grey background, TEXT and TEXT_2 are the texts on it
TEXT     = (0xef, 0xef, 0xef)
TEXT_2   = (0x9c, 0x9c, 0x9c)

GFX_STATE = {} # service -> holder name



class VisualsUtils():

    def gfx_holder(service: str):
        """name of whoever currently generates graphics of this service, None if free"""
        return GFX_STATE.get(service)



    def block_gfx(service: str, holder: str) -> bool:
        """True if the service was free and is now blocked"""
        if service in GFX_STATE:
            return False
        GFX_STATE[service] = str(holder)
        return True



    def unblock_gfx(service: str) -> None:
        GFX_STATE.pop(service, None)
