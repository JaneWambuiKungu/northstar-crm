"""Name matching shared by the importer and the data-entry screens, so a
person typing "kenya airways" in a form finds the existing "Kenya Airways"
account exactly the way the import merged them."""
import re


def account_key(name):
    """Same customer if names differ only in letter case, spacing or
    punctuation: "KENYA AIRWAYS" = "kenya Airways" = "Kenya-Airways"."""
    return re.sub(r"[^a-z0-9]+", " ", str(name).casefold()).strip()
