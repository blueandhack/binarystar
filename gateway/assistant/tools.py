"""The tools the model can be offered.

Every tool the model can be offered, in the order it gets them, each group with what the account must have
for it: Gmail connected (mail_on), a bank connected (bank_on), and the permissions given at Connect (drafts, calendar, Drive), or a
phone that takes notifications (push_on). A tool's name is its function's name here: tools/call runs it
with the arguments as given. approvals.py decides which calls wait for the user's Allow, webui-models.py
names each tool in the Assistant's prompt, and the chat page shows each by a readable name
(open-webui/brand/tool-names.js): test_assistant.py checks that each of them knows every tool.
"""

from . import attachments, bank, calendar, cases, dates, drafts, drive, flights, leave, letters, mail, maps, meetings, \
    money, packages, people, plan, prices, purchases, push, reminders, watcher, weather
from .bank import BANK_TOOLS, bank_on
from .calendar import CAL_READ_TOOLS, CAL_WRITE_TOOLS
from .cases import CASE_TOOLS
from .dates import DATES_TOOLS
from .drafts import DRAFT_TOOLS
from .drive import DRIVE_TOOLS
from .flights import FLIGHT_TOOLS
from .google import calendar_on, calendar_write_on, drafts_on, drive_on, mail_on
from .leave import LEAVE_TOOLS
from .letters import LETTER_TOOLS
from .mail import MAIL_TOOLS
from .maps import MAP_TOOLS
from .meetings import MEET_TOOLS
from .money import MONEY_TOOLS
from .packages import PKG_TOOLS
from .people import PEOPLE_TOOLS
from .plan import PLAN_READ_TOOLS, PLAN_WRITE_TOOLS
from .prices import PRICE_TOOLS
from .purchases import BUY_TOOLS
from .push import PUSH_TOOLS, push_on
from .reminders import REMINDER_TOOLS
from .watcher import WATCHER_TOOLS
from .weather import TRIP_TOOLS, WEATHER_TOOLS


def always():
    return True


def mail_and(*more):
    return lambda: mail_on() and all(f() for f in more)


TOOL_GROUPS = [
    (mail_on, MAIL_TOOLS),
    (drafts_on, DRAFT_TOOLS),
    (mail_and(calendar_on), CAL_READ_TOOLS + PLAN_READ_TOOLS),
    (mail_and(calendar_write_on), CAL_WRITE_TOOLS + PLAN_WRITE_TOOLS),
    (mail_and(drive_on), DRIVE_TOOLS),
    (bank_on, BANK_TOOLS),
    (push_on, PUSH_TOOLS),
    (always, WEATHER_TOOLS + LEAVE_TOOLS + MAP_TOOLS + PRICE_TOOLS),
    (mail_and(calendar_on), TRIP_TOOLS),
    (calendar_on, MEET_TOOLS),
    (always, WATCHER_TOOLS + REMINDER_TOOLS),
    (mail_on, DATES_TOOLS + MONEY_TOOLS + PEOPLE_TOOLS + PKG_TOOLS + BUY_TOOLS + CASE_TOOLS + LETTER_TOOLS + FLIGHT_TOOLS),
]


# A tool's name is the name of its function, in the module that offers it
FEATURES = (attachments, bank, calendar, cases, dates, drafts, drive, flights, leave, letters, mail, maps, meetings,
            money, packages, people, plan, prices, purchases, push, reminders, watcher, weather)
FUNCTIONS = {t["name"]: next(getattr(f, t["name"]) for f in FEATURES if hasattr(f, t["name"]))
             for _, group in TOOL_GROUPS for t in group}


assert all(callable(f) for f in FUNCTIONS.values())


def tools():
    """The tools this account has what it needs for, as tools/list gives them."""
    return [t for on, group in TOOL_GROUPS if on() for t in group]
