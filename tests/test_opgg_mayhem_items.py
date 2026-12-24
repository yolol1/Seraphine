import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

from app.lol.opgg import (
    Opgg,
    OpggDataParser,
    _extractMayhemItemsFromRsc,
    _normalizeChampionId,
)


def _section(title, rows):
    payload = json.dumps(rows, separators=(',', ':'))
    return f'"children":"{title}","component":{{"data":{payload}}}'


def _mayhem_rsc():
    stats = {'pick_rate': 50, 'play': 10, 'win_rate': 60}
    return ','.join([
        _section('Core builds', [{**stats, 'ids': [3078, 6333]}]),
        _section('Starter items', [{**stats, 'ids': [1036, 2003]}]),
        _section('Boots', [{**stats, 'ids': [3047]}]),
        _section('Items', [{**stats, 'ids': [3078]}, {**stats, 'ids': [6333]}]),
    ])


def test_special_champion_ids_normalize_to_base_ids():
    assert _normalizeChampionId(60036) == 36
    assert _normalizeChampionId(60086) == 86
    assert _normalizeChampionId(36) == 36


def test_extract_mayhem_items_from_rsc():
    raw = _extractMayhemItemsFromRsc(_mayhem_rsc())

    assert raw['core'][0]['ids'] == [3078, 6333]
    assert raw['starter'][0]['ids'] == [1036, 2003]
    assert raw['boots'][0]['ids'] == [3047]
    assert [row['ids'][0] for row in raw['items']] == [3078, 6333]


def test_parse_mayhem_items_normalizes_rsc_stats():
    raw = _extractMayhemItemsFromRsc(_mayhem_rsc())

    async def fake_icon(item_id):
        return f'icon-{item_id}'

    with patch('app.lol.opgg.safeGetItemIcon', fake_icon):
        parsed = asyncio.run(OpggDataParser.parseMayhemItems(raw))

    assert parsed['coreItems'][0] == {
        'icons': ['icon-3078', 'icon-6333'],
        'itemIds': [3078, 6333],
        'itemNames': ['', ''],
        'play': 10,
        'win': 6,
        'pickRate': 0.5,
    }
    assert parsed['lastItems'] == ['icon-3078', 'icon-6333']
    assert parsed['lastItemEntries'][0]['itemIds'] == [3078]


def test_mayhem_build_does_not_use_regular_aram_items():
    regular_aram = {
        'meta': {'version': '1.0'},
        'data': {
            'summary': {
                'id': 5,
                'average_stats': {
                    'win_rate': 0.5,
                    'pick_rate': 0.1,
                    'ban_rate': None,
                    'kda': 2.0,
                    'tier': 2,
                    'rank': 40,
                },
            },
            'core_items': [
                {'ids': [6657], 'play': 20, 'win': 10, 'pick_rate': 0.2},
            ],
        },
    }
    mayhem_items = {
        'core': [
            {'ids': [3078, 6333], 'play': 10, 'win': 6, 'pick_rate': 50},
        ],
    }

    async def fake_icon(item_id):
        return f'icon-{item_id}'

    async def run():
        opgg = Opgg()
        opgg.getChampionPositions = AsyncMock(return_value=[])
        opgg._Opgg__fetchChampionBuild = AsyncMock(return_value=regular_aram)
        opgg._Opgg__fetchMayhemItemsForChampion = AsyncMock(return_value=mayhem_items)
        opgg._Opgg__fetchMayhemAugmentsForChampion = AsyncMock(return_value=[])
        opgg._Opgg__fetchMayhemChampionSummary = AsyncMock(return_value=None)
        return await opgg.getChampionBuild('global', 'aram_mayhem', 901, 'none', 'all')

    with patch('app.lol.opgg.safeGetItemIcon', fake_icon), \
            patch('app.lol.opgg.safeGetChampionIcon', fake_icon), \
            patch('app.lol.opgg.safeGetChampionName', fake_icon):
        result = asyncio.run(run())

    core_items = result['data']['items']['coreItems']
    assert len(core_items) == 1
    assert core_items[0]['icons'] == ['icon-3078', 'icon-6333']
    assert 6657 not in result['data']['items']['lastItems']


def test_mayhem_build_hides_items_when_mode_data_is_unavailable():
    regular_aram = {
        'meta': {'version': '1.0'},
        'data': {
            'summary': {'id': 5, 'average_stats': {}},
            'core_items': [
                {'ids': [6657], 'play': 20, 'win': 10, 'pick_rate': 0.2},
            ],
        },
    }

    async def run():
        opgg = Opgg()
        opgg.getChampionPositions = AsyncMock(return_value=[])
        opgg._Opgg__fetchChampionBuild = AsyncMock(return_value=regular_aram)
        opgg._Opgg__fetchMayhemItemsForChampion = AsyncMock(return_value=None)
        opgg._Opgg__fetchMayhemAugmentsForChampion = AsyncMock(return_value=[])
        opgg._Opgg__fetchMayhemChampionSummary = AsyncMock(return_value=None)
        return await opgg.getChampionBuild('global', 'aram_mayhem', 902, 'none', 'all')

    async def fake_icon(item_id):
        return f'icon-{item_id}'

    with patch('app.lol.opgg.safeGetItemIcon', fake_icon), \
            patch('app.lol.opgg.safeGetChampionIcon', fake_icon):
        result = asyncio.run(run())

    assert result['data']['items'] == {
        'boots': [],
        'startItems': [],
        'coreItems': [],
        'lastItems': [],
    }


def test_failed_rsc_response_is_not_cached():
    class Response:
        def __init__(self, status, text):
            self.status = status
            self._text = text

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def text(self):
            return self._text

    class Session:
        def __init__(self):
            self.calls = 0
            self.closed = False
            self.responses = [Response(503, 'unavailable'), Response(200, 'ok')]

        def get(self, *args, **kwargs):
            response = self.responses[self.calls]
            self.calls += 1
            return response

    async def run():
        opgg = Opgg()
        opgg.webSession = Session()
        first = await opgg._Opgg__fetchRsc('/mayhem-test')
        second = await opgg._Opgg__fetchRsc('/mayhem-test')
        return first, second, opgg.webSession.calls

    first, second, calls = asyncio.run(run())

    assert first is None
    assert second == 'ok'
    assert calls == 2


def test_mayhem_items_use_dedicated_rsc_session():
    response = MagicMock(status=200)
    response.__aenter__ = AsyncMock(return_value=response)
    response.__aexit__ = AsyncMock(return_value=False)
    response.text = AsyncMock(return_value='item page')

    poisoned_session = MagicMock(closed=False)
    poisoned_session.get.side_effect = AssertionError('augment session must not be used')
    item_session = MagicMock(closed=False)
    item_session.get.return_value = response

    async def run():
        opgg = Opgg()
        opgg.webSession = poisoned_session
        opgg.mayhemItemSession = item_session
        return await opgg._Opgg__fetchMayhemItemRsc('/lol/modes/aram-mayhem/vi/items')

    assert asyncio.run(run()) == 'item page'
    poisoned_session.get.assert_not_called()
    item_session.get.assert_called_once()


def test_cached_empty_mayhem_build_retries_items():
    cached = {
        'data': {
            'items': {
                'boots': [],
                'startItems': [],
                'coreItems': [],
                'lastItems': [],
            },
        },
        'version': '1.0',
        'mode': 'aram_mayhem',
    }
    mayhem_items = {
        'core': [
            {'ids': [3078, 6333], 'play': 10, 'win': 6, 'pick_rate': 50},
        ],
    }

    async def fake_icon(item_id):
        return f'icon-{item_id}'

    async def run():
        opgg = Opgg()
        opgg._Opgg__getChampionBuildCached = AsyncMock(return_value=cached)
        opgg._Opgg__fetchMayhemItemsForChampion = AsyncMock(return_value=mayhem_items)
        return await opgg.getChampionBuild('kr', 'aram_mayhem', 254, 'none', 'emerald_plus')

    with patch('app.lol.opgg.safeGetItemIcon', fake_icon):
        result = asyncio.run(run())

    assert result['data']['items']['coreItems'][0]['icons'] == [
        'icon-3078', 'icon-6333',
    ]


def test_mayhem_fetches_items_before_cached_build_and_augments():
    calls = []
    mayhem_items = {
        'core': [
            {'ids': [3078, 6333], 'play': 10, 'win': 6, 'pick_rate': 50},
        ],
    }
    cached = {
        'data': {
            'items': {
                'boots': [],
                'startItems': [],
                'coreItems': [],
                'lastItems': [],
            },
        },
    }

    async def fake_icon(item_id):
        return f'icon-{item_id}'

    async def run():
        opgg = Opgg()

        async def fetch_items(champion_id):
            calls.append(('items', champion_id))
            return mayhem_items

        async def load_cached_build(*args):
            calls.append(('build', args[2]))
            return cached

        opgg._Opgg__fetchMayhemItemsForChampion = fetch_items
        opgg._Opgg__getChampionBuildCached = load_cached_build
        return await opgg.getChampionBuild('kr', 'aram_mayhem', 254, 'none', 'emerald_plus')

    with patch('app.lol.opgg.safeGetItemIcon', fake_icon):
        asyncio.run(run())

    assert calls == [('items', 254), ('build', 254)]


def test_mayhem_build_normalizes_special_champion_id_before_request():
    async def run():
        opgg = Opgg()
        opgg._Opgg__fetchMayhemItemsForChampion = AsyncMock(return_value=None)
        opgg._Opgg__getChampionBuildCached = AsyncMock(return_value={
            'data': {'items': {}},
        })
        await opgg.getChampionBuild(
            'kr', 'aram_mayhem', 60036, 'none', 'emerald_plus')
        return opgg

    opgg = asyncio.run(run())

    opgg._Opgg__fetchMayhemItemsForChampion.assert_awaited_once_with(36)
    assert opgg._Opgg__getChampionBuildCached.await_args.args[2] == 36
