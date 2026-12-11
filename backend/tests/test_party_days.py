"""The party view with days before the campaign starts (notes may be dated below 0). No database needed."""
from atlas import party
from graph import builders as b
from graph.world import WorldView


def test_an_event_before_day_0_counts_as_somewhere_the_party_has_been():
    band = b.entity("Faction", "The Test Band", is_party=True, start=-30)
    inn = b.entity("Location", "The Brass Kettle", location_type="tavern", start=-30)
    hall = b.entity("Location", "The Old Hall", location_type="hall", start=-30)
    feast = b.event("A feast at the Kettle", "The band was feasted.", day=-19, event_type="social",
                    actors=[band["@id"]], location=inn["@id"])
    later = b.event("A meeting at the Hall", "The band met its patron.", day=-5, event_type="social",
                    actors=[band["@id"]], location=hall["@id"])
    pv = party.view(WorldView([band, inn, hall, feast, later], 0))  # raised KeyError before: day -19 < -1
    assert pv.places[inn["@id"]] == party.VISITED and pv.places[hall["@id"]] == party.VISITED
    assert pv.where == hall["@id"]  # the latest place, even with every day below 0
