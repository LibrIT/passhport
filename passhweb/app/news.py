# -*-coding:Utf-8 -*-
"""What's new: short presentations of a feature, on the real pages, and the
achievements, ranks and themes they give. Never mandatory.

To present a new feature, add an entry to ITEMS. icon: one of Font Awesome,
on the badge. Each step is a bubble:
  page   address where it is ({me}: name of the user, {group}: their first
         group), the one of the previous step by default
  on     what it shows: selectors, the first one which is on the page is used
  click  button to open first, if it is closed
  title, text  3 sentences at most, without HTML
  wait   PaSSHport sees when it is done: "config", "session" or "desktop"
  done   "Done" instead of "Next", for what PaSSHport can't see
  needs  only if all these words are true for this user and this bastion, see
         user_news() in views.py. What is switched off is never presented: a
         feature which has a setting needs a word here
Never ask to change something on the bastion: show where it is, and why."""

ITEMS = [
    {"key": "dashboard", "title": "Your dashboard", "needs": ["superadmin"],
     "badge": "On deck", "icon": "compass", "steps": [
        {"page": "/index", "on": [".flags", ".fine"], "title": "Start here",
         "text": "What needs you, the most urgent in red. Click one to see "
                 "who or what."},
        {"on": [".live"], "title": "Who is connected",
         "text": "Right now, and just before."},
        {"on": [".rings"], "title": "How safe is it?",
         "text": "The closer to 100%, the better. Click a ring to see who "
                 "or what is missing."}]},
    {"key": "servers", "title": "Your servers", "needs": ["not superadmin"],
     "badge": "Home port", "icon": "anchor", "steps": [
        {"page": "/index", "on": [".servers", ".box"],
         "title": "Your servers",
         "text": "All you can access, the last used first. Each one has its "
                 "buttons."},
        {"on": ['a[href="/guides"]'], "title": "Lost?", "needs": ["sshkey"],
         "text": "The guides have the commands ready to copy, with the names "
                 "of your servers."}]},
    {"key": "group", "title": "Your group", "needs": ["manager"],
     "badge": "Crew chief", "icon": "users", "steps": [
        {"page": "/edit/usergroup/{group}#users",
         "on": ["#tab-users"], "title": "Who is in your group",
         "text": "You add and remove people yourself. No need for an admin."},
        {"page": "/edit/usergroup/{group}#targets",
         "on": ["#tab-targets"], "title": "What it opens",
         "text": "Everybody in the group reaches these servers. Somebody "
                 "leaves the group, and it is over for them."}]},
    {"key": "sessions", "title": "Watch a session again",
     "needs": ["superadmin"],
     "badge": "Instant replay", "icon": "history", "steps": [
        {"page": "/sessions", "on": ["#filters"], "title": "Find a session",
         "text": "By user, target or date."},
        {"on": ["#text"], "title": "Or by what was on the screen",
         "text": "Who stopped that service? Give the target and a word: the "
                 "sessions which show it come out."},
        {"on": ['#list a[href^="/sessions/"]', "#list"],
         "title": "Watch it again",
         "text": "As a video. You can go faster, and skip the silences."}]},
    {"key": "access", "title": "Who can go where", "needs": ["superadmin"],
     "badge": "Gatekeeper", "icon": "dungeon", "steps": [
        {"page": "/edit/user/{me}#targets", "on": ["#tab-targets"],
         "title": "All that a user can reach",
         "text": "Here it is your own page. Each line says where the access "
                 "comes from, and when it ends."},
        {"page": "/list/target", "on": [".figures"],
         "title": "And the other way round",
         "text": "These figures are filters. Click one: targets that nobody "
                 "uses, or that nobody can reach."}]},
    {"key": "accounts", "title": "Protect the accounts",
     "needs": ["superadmin"],
     "badge": "Night watch", "icon": "moon", "steps": [
        {"page": "/edit/user/{me}#keys",
         "on": ["#mfa_method", "#tab-keys"], "title": "Impose the MFA",
         "needs": ["mfaused"],
         "text": "For one user, here. For many at once, in the list of the "
                 "users or in a usergroup."},
        {"page": "/edit/user/{me}#hours", "on": ["#hourschoice"],
         "title": "Only at some hours",
         "text": "Paint the week with the mouse. What is open is closed at "
                 "the end."},
        {"page": "/edit/user/{me}#hours", "on": ["#ends"],
         "title": "And until some day",
         "text": "For a contractor for example. Nothing to remember when "
                 "they leave."}]},
    {"key": "keys", "title": "Keys of the servers",
     "needs": ["superadmin", "targetkeys"],
     "badge": "Locksmith", "icon": "key",
     "steps": [
        {"page": "/list/target", "on": ["#showkeys", ".figures"],
         "title": "One key for each server",
         "text": "PaSSHport gives each server its own key, and changes it "
                 "regularly. A stolen key opens one server, not all of "
                 "them."},
        {"click": "#showkeys", "on": ["#targetkeys", ".figures"],
         "title": "The rescue key",
         "text": "It is your only way to the servers if PaSSHport is lost. "
                 "It stays out of the bastion, somewhere safe."}]},
    {"key": "config", "title": "SSH without typing",
     "needs": ["ssh", "sshkey", "names"],
     "badge": "No more typing", "icon": "keyboard",
     "steps": [
        {"page": "/guides#configure", "on": ["#configure .cmd"],
         "title": "Type this in your terminal", "wait": "config",
         "text": "PaSSHport writes the list of your servers for you."},
        {"on": ["#configure .step:nth-of-type(3) ~ .cmd"],
         "title": "Now this one", "done": True,
         "text": "It tells SSH to use the file. Only once. If you already "
                 "did it, go on."},
        {"on": ["#configure pre ~ .cmd"], "wait": "session",
         "title": "And try it",
         "text": "One word, and you are on your server."}]},
    {"key": "mfa", "title": "Your second factor", "needs": ["mfa"],
     "badge": "Touch to prove it", "icon": "fingerprint", "steps": [
        {"page": "/edit/user/{me}#keys", "needs": ["fido2"],
         "on": ["#sshkeys", "#tab-keys"], "title": "Your security key",
         "text": "It blinks when you connect: touch it. A stolen password "
                 "or file is not enough to be you."},
        {"page": "/edit/user/{me}#keys", "needs": ["not fido2"],
         "on": ["#sshkeys + .row2", "#tab-keys"],
         "title": "Your second factor",
         "text": "PaSSHport asks for it when you connect. A stolen password "
                 "or key is not enough to be you."},
        {"page": "/guides#second", "on": ["#second", "#guides"],
         "needs": ["sshkey", "fido2"], "title": "Keep a spare one",
         "text": "With two keys, losing one is not a problem. Here is how to "
                 "connect with the second."},
        {"page": "/guides#phone", "on": ["#phone", "#guides"],
         "needs": ["sshkey", "totp"], "title": "Keep a spare one",
         "text": "With two phones, losing one is not a problem. Here is how "
                 "to add the second."}]},
    {"key": "browser", "title": "Servers in the browser",
     "needs": ["ssh", "webssh"],
     "badge": "Look ma, no terminal", "icon": "bicycle",
     "steps": [
        {"page": "/index?view=me", "on": ['a[href^="/terminal/"]'],
         "title": "Click it", "wait": "session",
         "text": "A terminal opens in a new tab. Then come back here."},
        {"needs": ["webfiles"], "on": ['a[href^="/files/"]'],
         "title": "And your files",
         "text": "Drop a file there, and it is on the server. To get one, click "
                 "it."}]},
    {"key": "windows", "title": "Windows servers", "needs": ["rdp"],
     "badge": "Through the window", "icon": "window-maximize", "steps": [
        {"page": "/index?view=me", "needs": ["webssh"],
         "on": ['a[href^="/desktop/"]'], "title": "Click it",
         "wait": "desktop",
         "text": "The desktop opens in a new tab. No Windows password to "
                 "type."},
        {"page": "/guides#desktop", "needs": ["sshkey"],
         "on": ["#desktop .get", "#desktop"],
         "title": "Or from your computer",
         "text": "Keep this small file. A double click, and you choose your "
                 "server."},
        {"page": "/guides#desktop", "needs": ["not sshkey"],
         "on": ["#desktop"], "title": "Or from your computer",
         "text": "Type this address in your remote desktop."}]},
    {"key": "look", "title": "Your colours", "needs": [],
     "badge": "Fresh paint", "icon": "paint-roller", "steps": [
        {"page": "/edit/user/{me}#overview", "on": ["#themes"],
         "title": "Choose your theme",
         "text": "The dark one is for everybody. The others come with your "
                 "rank."}]}]

RANKS = ["Noob", "Silver", "Gold", "Platinum", "Diamond"]
# Share of their own achievements, in %, for each rank
SHARES = [0, 25, 50, 75, 100]
# name, text, rank which opens it, its colours in the page (page, card, main).
# The colours: static/librit/theme.css, passhport/ui_utils/theme.py for SSH
THEMES = [("light", "Light", 0, "#f4f6f9 #ffffff #2a759f"),
          ("dark", "Dark", 0, "#161c22 #212a33 #62b0dc"),
          ("nord", "Nord", 1, "#2e3440 #3b4252 #88c0d0"),
          ("gruvbox", "Gruvbox", 2, "#282828 #32302f #fabd2f"),
          ("catppuccin-latte", "Catppuccin Latte", 3,
           "#e9ecf2 #eff1f5 #8839ef"),
          ("catppuccin", "Catppuccin Mocha", 3, "#181825 #1e1e2e #cba6f7"),
          ("diamond", "Diamond", 4, "#0a1020 #121b31 #7de3f4")]
# Not in a rank: who finds it has it
SECRETS = {"konami": ("phosphor", "Phosphor", 0, "#020a04 #04140a #3dff7c")}
WAITS = ("config", "session", "desktop")


def concerns(entry, facts):
    """Is this item, or this step, for this user?"""
    return all(word[4:] not in facts if word.startswith("not ")
               else word in facts for word in entry.get("needs", []))


def items_for(facts, names):
    """What this user can follow, in order, with the addresses of their own
       pages. names: {"me": ..., "group": ...}, already quoted"""
    found = []
    for item in ITEMS:
        if not concerns(item, facts):
            continue
        steps, page = [], ""
        for step in item["steps"]:
            page = step.get("page", page)
            if concerns(step, facts):
                steps.append(dict(
                    {k: v for k, v in step.items() if k != "needs"},
                    page=page.format(**names)))
        if steps:
            found.append({"key": item["key"], "title": item["title"],
                          "badge": item["badge"], "icon": item["icon"],
                          "steps": steps})
    return found


def rank_of(items, done, best=0):
    """Rank of a user, never lower than their best one"""
    share = 100 * sum(i["key"] in done for i in items) / len(items) \
        if items else 0
    return max([best] + [r for r, least in enumerate(SHARES)
                         if share >= least])


def all_themes(done):
    return THEMES + [theme for key, theme in SECRETS.items() if key in done]


def themes_for(rank, done=()):
    return [t[0] for t in all_themes(done) if t[2] <= rank]
