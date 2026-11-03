"""
title: Tutto l'archivio
description: Cerca in tutto l'archivio anche se nella chat è nominato un fascicolo.
version: 1.0.0
"""


class Filter:
    def __init__(self):
        # Shown as an on/off chip under the chat input; inlet runs only while it is on.
        self.toggle = True

    async def inlet(self, body: dict) -> dict:
        # Read by core, which then ignores the case folder named in the chat.
        body["archive_scope"] = "all"
        return body
