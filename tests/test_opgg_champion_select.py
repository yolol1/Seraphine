import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.lol.tools import (
    ChampionSelection,
    getOpggModeByQueueId,
    resolveChampionSelectQueueId,
    showOpggBuild,
)


def _champ_select_session(champion_id=254):
    return {
        'localPlayerCellId': 1,
        'actions': [],
        'benchEnabled': True,
        'myTeam': [{
            'cellId': 1,
            'championId': champion_id,
            'assignedPosition': '',
        }],
    }


def test_unknown_queue_is_not_guessed_as_ranked():
    assert getOpggModeByQueueId(2400) == 'aram_mayhem'
    assert getOpggModeByQueueId(3270) == 'aram_mayhem'
    assert getOpggModeByQueueId(
        999999, {'gameMode': 'KIWI', 'mapId': 12}) == 'aram_mayhem'
    assert getOpggModeByQueueId(450) == 'aram'
    assert getOpggModeByQueueId(420) == 'ranked'
    assert getOpggModeByQueueId(0) == ''
    assert getOpggModeByQueueId(999999) == ''


def test_resolve_champion_select_queue_retries_gameflow():
    selection = ChampionSelection()
    gameflow = AsyncMock(side_effect=[
        {},
        {'gameData': {'queue': {'id': 2400}}},
    ])

    with patch('app.lol.tools.connector.getGameflowSession', gameflow):
        result = asyncio.run(
            resolveChampionSelectQueueId(selection, retries=2, delay=0))

    assert result == 2400
    assert selection.queueId == 2400
    assert gameflow.await_count == 2


def test_unresolved_queue_defers_opgg_without_poisoning_dedupe():
    selection = ChampionSelection()
    emit = MagicMock()

    with patch('app.lol.tools.resolveChampionSelectQueueId',
               AsyncMock(return_value=None)), \
            patch('app.lol.tools.signalBus',
                  SimpleNamespace(toOpggBuildInterface=emit)):
        shown = asyncio.run(showOpggBuild(
            _champ_select_session(), selection))

    assert shown is False
    assert selection.opggShowChampionId is None
    emit.emit.assert_not_called()


def test_resolved_mayhem_queue_emits_correct_mode():
    selection = ChampionSelection()
    selection.queueId = 3270
    emit = MagicMock()

    with patch('app.lol.tools.signalBus',
               SimpleNamespace(toOpggBuildInterface=emit)):
        shown = asyncio.run(showOpggBuild(
            _champ_select_session(254), selection))

    assert shown is True
    assert selection.opggShowChampionId == 254
    emit.emit.assert_called_once_with(254, 'aram_mayhem', '')
