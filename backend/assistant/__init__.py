"""The DM assistant: a chat where a model looks things up in the open world and proposes changes the DM reviews.

``tools`` holds the tools (look-ups, and changes tried on a :class:`tools.Draft` of the world, never on canon);
``chat`` holds conversations, the model's loop and saving what the DM ticked.
"""
