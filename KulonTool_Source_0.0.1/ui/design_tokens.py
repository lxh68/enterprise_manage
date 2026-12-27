"""KULON desktop design tokens. No business or persistence dependencies."""
from dataclasses import dataclass

FONT_FAMILY = "Microsoft YaHei UI"
FONT_BODY = (FONT_FAMILY, 9)
FONT_LABEL = (FONT_FAMILY, 9)
FONT_SECTION = (FONT_FAMILY, 10, "bold")
FONT_TITLE = (FONT_FAMILY, 15, "bold")
SPACE = (4, 8, 12, 16, 24)
ACCENTS = {
    "kulon": ("#16865D", "#116B4B"), "blue": ("#2877B7", "#1D6097"),
    "dark-blue": ("#275584", "#1D4166"), "green": ("#38804B", "#286039"),
    "purple": ("#7952B3", "#603E94"), "orange": ("#B85C16", "#924710"),
}

def blend(first, second, proportion):
    return "#" + "".join(f"{round(int(first[i:i+2],16)*(1-proportion)+int(second[i:i+2],16)*proportion):02x}" for i in (1,3,5))

@dataclass(frozen=True)
class Palette:
    primary: str
    hover: str
    primary_light: str
    sidebar: str
    background: str
    surface: str
    text: str
    secondary: str
    border: str
    divider: str
    disabled: str
    danger: str = "#D94B4B"
    danger_hover: str = "#B53535"

    @property
    def accent_text(self):
        return blend(self.primary,'#FFFFFF',.60) if self.background=='#17212D' else self.primary


def palette(color="kulon", dark=False):
    primary, hover = ACCENTS.get(color, ACCENTS["kulon"])
    surface = "#202B39" if dark else "#FFFFFF"
    return Palette(primary, hover, blend(surface, primary, .20 if dark else .10),
                   "#142E29" if dark else "#105C46", "#17212D" if dark else "#F4F6F8",
                   surface, "#E6EDF4" if dark else "#202C3C", "#9AAABD" if dark else "#667589",
                   "#3A4859" if dark else "#D7DEE7", "#303D4D" if dark else "#E8ECF0",
                   "#283544" if dark else "#F0F2F5")
