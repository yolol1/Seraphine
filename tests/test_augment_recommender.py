from app.lol.augment_recommender import AugmentRecommender


def test_tier_override_limits_candidates_to_selected_tier():
    all_augments = [
        [{'id': 1, 'name': 'Silver', 'pickRate': 3.0, 'winRate': 80}],
        [{'id': 2, 'name': 'Gold', 'pickRate': 5.0, 'winRate': 88}],
        [{'id': 3, 'name': 'Prismatic', 'pickRate': 2.0, 'winRate': 90}],
    ]

    result = AugmentRecommender().recommend(
        selectedAugIds=[2],
        allAugments=all_augments,
        tierOverride='prismatic',
    )

    assert [rec['aug']['id'] for rec in result] == [3]
    assert all(rec['tier'] == 'prismatic' for rec in result)
