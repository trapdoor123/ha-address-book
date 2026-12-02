from addressbook.web import short_places


def test_short_places():
    assert short_places("UK 1st Class") == "UK 1st Class"
    assert short_places("USA, Canada, Mexico") == "USA, Canada, Mexico"
    assert short_places("Belgium, France, Germany, Ireland") == "Belgium, France +2"
