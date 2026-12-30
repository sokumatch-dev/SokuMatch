"""SokuMatch client. Protocol identifiers remain compatible with S11."""
__version__ = "1.0.11"

def display_version(value=__version__):
    parts=value.split(".")
    return ".".join(parts[:2]) if len(parts)==3 and parts[2]=="0" else value
