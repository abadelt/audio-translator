"""Delivery of the Language Channels to Listeners over LiveKit (PROJ-4)."""

import warnings

# PyJWT warns about short HMAC keys, e.g. the LiveKit development keys. They are refused on
# the network anyway (AK-37); the warning would only clutter the terminal.
warnings.filterwarnings("ignore", message="The HMAC key is")
