"""The World in Flashcards generator: region codes in, Anki .apkg out.

Layer boundaries are deliberate and enforced by import direction:

    codes  -> pure syntax, no I/O
    boundaries -> code -> geometry + attributes (knows nothing about Anki)
    render -> geometry -> PNG (knows nothing about Anki)
    media  -> naming, cache keys, collision detection
    notes  -> region record -> note fields / guid / tags (knows nothing about maps)
    deck   -> genanki assembly (knows nothing about projections)
"""
