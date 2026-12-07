"""Our own city plans (stage 2 of drawing town plans ourselves): a city generated where the town is on the atlas.

* :mod:`atlas.citygen.site` reads the town's surroundings from the atlas (land, coast, the roads that reach it) into
  a local frame in metres (x east, y north, origin the town).
* :mod:`atlas.citygen.plan` lays the city out in that frame from a :class:`~atlas.citygen.plan.Spec` (population,
  style, walls, port, landmarks, district names) and returns it in the shape Watabou's City Generator exports
  (``atlas.townmap``), plus layers of its own (``towers``, ``landmarks``, ``aqueducts``), so the globe, the key and
  the pins work the same for either.
"""
