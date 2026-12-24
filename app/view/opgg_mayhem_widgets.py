"""ARAM: Mayhem 专用出装组件。"""

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel,
                             QSizePolicy, QVBoxLayout, QWidget)

from app.components.champion_icon_widget import RoundedLabel
from app.lol.connector import connector


def _clearLayout(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            # deleteLater 要等下一轮事件循环，先隐藏可避免加载态与内容重叠。
            widget.hide()
            widget.deleteLater()
        elif item.layout() is not None:
            _clearLayout(item.layout())


def _percent(value):
    try:
        value = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return value if value > 1 else value * 100


def _winRate(entry):
    play = int(entry.get('play') or 0)
    win = int(entry.get('win') or 0)
    return win / play * 100 if play > 0 else 0.0


def _itemName(itemId, fallback=''):
    try:
        name = connector.manager.getItemName(int(itemId))
        if name:
            return name
    except (AttributeError, KeyError, TypeError, ValueError):
        pass
    return fallback or (f'装备 {itemId}' if itemId is not None else '装备')


class MayhemHeroCard(QFrame):
    """英雄摘要 + 海克斯大乱斗胜率/登场率。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('mayhemHeroCard')
        self.hBoxLayout = QHBoxLayout(self)
        self.hBoxLayout.setContentsMargins(14, 12, 14, 12)
        self.hBoxLayout.setSpacing(12)

        self.icon = RoundedLabel(borderWidth=0, radius=7.0)
        self.icon.setFixedSize(52, 52)

        self.identityLayout = QVBoxLayout()
        self.identityLayout.setContentsMargins(0, 0, 0, 0)
        self.identityLayout.setSpacing(2)
        self.nameLabel = QLabel(self.tr('未选择英雄'))
        self.nameLabel.setObjectName('mayhemHeroName')
        self.subtitleLabel = QLabel(self.tr('海克斯大乱斗'))
        self.subtitleLabel.setObjectName('mayhemHeroSubtitle')
        self.identityLayout.addWidget(self.nameLabel)
        self.identityLayout.addWidget(self.subtitleLabel)

        self.metricLayout = QHBoxLayout()
        self.metricLayout.setContentsMargins(0, 0, 0, 0)
        self.metricLayout.setSpacing(18)
        self.winRateValue = self._addMetric(self.tr('胜率'))
        self.pickRateValue = self._addMetric(self.tr('登场率'))

        self.hBoxLayout.addWidget(self.icon)
        self.hBoxLayout.addLayout(self.identityLayout, 1)
        self.hBoxLayout.addLayout(self.metricLayout)

    def _addMetric(self, title):
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        value = QLabel('--')
        value.setObjectName('mayhemMetricValue')
        value.setAlignment(Qt.AlignCenter)
        label = QLabel(title)
        label.setObjectName('mayhemMetricLabel')
        label.setAlignment(Qt.AlignCenter)
        layout.addWidget(value)
        layout.addWidget(label)
        self.metricLayout.addLayout(layout)
        return value

    def setIdentity(self, name='', icon=''):
        if icon:
            self.icon.setPicture(icon)
        if name:
            self.nameLabel.setText(name)

    def setLoading(self, name=''):
        self.setIdentity(name=name)
        self.subtitleLabel.setText(self.tr('正在加载海克斯数据…'))
        self.winRateValue.setText('--')
        self.pickRateValue.setText('--')

    def setWaiting(self):
        self.icon.setPicture('')
        self.nameLabel.setText(self.tr('等待当前英雄'))
        self.subtitleLabel.setText(self.tr('海克斯大乱斗选人'))
        self.winRateValue.setText('--')
        self.pickRateValue.setText('--')

    def updateData(self, summary):
        summary = summary or {}
        self.setIdentity(
            name=summary.get('name') or '',
            icon=summary.get('icon') or '',
        )
        parts = [self.tr('海克斯大乱斗')]
        tier = summary.get('tier')
        rank = summary.get('rank')
        if tier:
            parts.append(f'T{tier}')
        if rank:
            parts.append(f'#{rank}')
        winRate = summary.get('winRate')
        pickRate = summary.get('pickRate')
        if winRate is None and pickRate is None:
            parts.append(self.tr('暂无数据'))
        self.subtitleLabel.setText('  ·  '.join(parts))
        self.winRateValue.setText(
            '--' if winRate is None else f'{_percent(winRate):.1f}%')
        self.pickRateValue.setText(
            '--' if pickRate is None else f'{_percent(pickRate):.1f}%')


class _ItemIcons(QWidget):
    def __init__(self, icons, names=None, size=28, parent=None):
        super().__init__(parent)
        self.hBoxLayout = QHBoxLayout(self)
        self.hBoxLayout.setContentsMargins(0, 0, 0, 0)
        self.hBoxLayout.setSpacing(3)
        names = names or []
        icons = icons or []
        for index, icon in enumerate(icons):
            label = RoundedLabel(
                icon, radius=3.0, borderWidth=1,
                borderColor=QColor(71, 82, 96, 120),
            )
            label.setFixedSize(size, size)
            name = names[index] if index < len(names) else ''
            if name:
                label.setToolTip(name)
            self.hBoxLayout.addWidget(label)
            if index < len(icons) - 1:
                arrow = QLabel('›')
                arrow.setObjectName('mayhemArrow')
                arrow.setAlignment(Qt.AlignCenter)
                arrow.setFixedWidth(10)
                self.hBoxLayout.addWidget(arrow)


class MayhemOptionRow(QFrame):
    """一组装备组合及简短统计。"""

    def __init__(self, entry, compact=False, parent=None):
        super().__init__(parent)
        self.setObjectName('mayhemOptionRow')
        self.hBoxLayout = QHBoxLayout(self)
        self.hBoxLayout.setContentsMargins(8, 5, 8, 5)
        self.hBoxLayout.setSpacing(8)

        icons = entry.get('icons') or []
        names = entry.get('itemNames') or []
        itemIds = entry.get('itemIds') or []
        names = [
            _itemName(itemIds[i] if i < len(itemIds) else None, names[i] if i < len(names) else '')
            for i in range(len(icons))
        ]
        self.icons = _ItemIcons(icons, names, size=26 if compact else 28)

        play = int(entry.get('play') or 0)
        lowSample = 0 < play < 5
        if lowSample:
            statText = f'{play} 场'
        else:
            statText = f'{_winRate(entry):.1f}%  ·  {play} 场'
        self.statLabel = QLabel(statText)
        self.statLabel.setObjectName('mayhemOptionStat')
        self.statLabel.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self.hBoxLayout.addWidget(self.icons)
        self.hBoxLayout.addStretch()
        self.hBoxLayout.addWidget(self.statLabel)
        if lowSample:
            badge = QLabel(self.tr('样本少'))
            badge.setObjectName('mayhemSampleBadge')
            self.hBoxLayout.addWidget(badge)


class _ItemTile(QFrame):
    def __init__(self, entry, parent=None):
        super().__init__(parent)
        self.setObjectName('mayhemItemTile')
        self.setMinimumWidth(128)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.hBoxLayout = QHBoxLayout(self)
        self.hBoxLayout.setContentsMargins(7, 5, 7, 5)
        self.hBoxLayout.setSpacing(7)

        names = entry.get('itemNames') or []
        itemIds = entry.get('itemIds') or []
        fallback = names[0] if names else ''
        name = _itemName(itemIds[0] if itemIds else None, fallback)
        icon = RoundedLabel(
            entry.get('icon', ''), radius=3.0, borderWidth=1,
            borderColor=QColor(71, 82, 96, 120),
        )
        icon.setFixedSize(28, 28)
        icon.setToolTip(name)

        textLayout = QVBoxLayout()
        textLayout.setContentsMargins(0, 0, 0, 0)
        textLayout.setSpacing(0)
        nameLabel = QLabel(name)
        nameLabel.setObjectName('mayhemItemName')
        nameLabel.setMaximumWidth(92)
        nameLabel.setToolTip(name)
        playLabel = QLabel(f"{int(entry.get('play') or 0)} 场")
        playLabel.setObjectName('mayhemItemMeta')
        textLayout.addWidget(nameLabel)
        textLayout.addWidget(playLabel)

        self.hBoxLayout.addWidget(icon)
        self.hBoxLayout.addLayout(textLayout, 1)


class MayhemBuildSection(QFrame):
    """海克斯大乱斗专用出装卡片。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('mayhemCard')
        self.vBoxLayout = QVBoxLayout(self)
        self.vBoxLayout.setContentsMargins(14, 12, 14, 12)
        self.vBoxLayout.setSpacing(8)
        self.content = QWidget()
        self.contentLayout = QVBoxLayout(self.content)
        self.contentLayout.setContentsMargins(0, 0, 0, 0)
        self.contentLayout.setSpacing(8)
        self.vBoxLayout.addWidget(self.content)
        self.showLoading()

    def _header(self, title, meta=''):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        titleLabel = QLabel(title)
        titleLabel.setObjectName('mayhemCardTitle')
        row.addWidget(titleLabel)
        row.addStretch()
        if meta:
            metaLabel = QLabel(meta)
            metaLabel.setObjectName('mayhemCardMeta')
            row.addWidget(metaLabel)
        self.contentLayout.addLayout(row)

    def _message(self, text):
        label = QLabel(text)
        label.setObjectName('mayhemEmptyState')
        label.setAlignment(Qt.AlignCenter)
        label.setMinimumHeight(58)
        label.setWordWrap(True)
        self.contentLayout.addWidget(label)

    def showLoading(self):
        _clearLayout(self.contentLayout)
        self._header(self.tr('推荐出装'), 'OP.GG')
        self._message(self.tr('正在加载海克斯专用出装…'))

    def showWaiting(self):
        _clearLayout(self.contentLayout)
        self._header(self.tr('推荐出装'), 'OP.GG')
        self._message(self.tr('等待当前英雄出现…'))

    def showError(self, text=''):
        _clearLayout(self.contentLayout)
        self._header(self.tr('推荐出装'), 'OP.GG')
        self._message(text or self.tr('出装加载失败，请点击底部“刷新”重试'))

    def updateData(self, items):
        items = items or {}
        starts = items.get('startItems') or []
        boots = items.get('boots') or []
        cores = items.get('coreItems') or []
        common = items.get('lastItemEntries') or []
        if not any((starts, boots, cores, common)):
            self.showError(self.tr('OP.GG 暂未提供该英雄的海克斯专用出装'))
            return

        _clearLayout(self.contentLayout)
        self._header(self.tr('推荐出装'), self.tr('OP.GG 海克斯专用'))

        if starts or boots:
            pairLayout = QHBoxLayout()
            pairLayout.setContentsMargins(0, 0, 0, 0)
            pairLayout.setSpacing(8)
            pairLayout.addWidget(self._group(self.tr('出门装'), starts[:3]), 1)
            pairLayout.addWidget(self._group(self.tr('鞋子'), boots[:3]), 1)
            self.contentLayout.addLayout(pairLayout)

        if cores:
            self._subtitle(self.tr('核心套装'), self.tr('按常见组合排列'))
            for entry in cores[:3]:
                self.contentLayout.addWidget(MayhemOptionRow(entry))

        if common:
            self._subtitle(self.tr('常见成装'), self.tr('高频完成装备'))
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(6)
            grid.setVerticalSpacing(6)
            for index, entry in enumerate(common[:12]):
                grid.addWidget(_ItemTile(entry), index // 3, index % 3)
            for column in range(3):
                grid.setColumnStretch(column, 1)
            self.contentLayout.addLayout(grid)

    def _subtitle(self, title, meta=''):
        row = QHBoxLayout()
        row.setContentsMargins(0, 2, 0, 0)
        label = QLabel(title)
        label.setObjectName('mayhemSubTitle')
        row.addWidget(label)
        row.addStretch()
        if meta:
            metaLabel = QLabel(meta)
            metaLabel.setObjectName('mayhemCardMeta')
            row.addWidget(metaLabel)
        self.contentLayout.addLayout(row)

    def _group(self, title, entries):
        group = QFrame()
        group.setObjectName('mayhemGroup')
        layout = QVBoxLayout(group)
        layout.setContentsMargins(7, 7, 7, 7)
        layout.setSpacing(4)
        label = QLabel(title)
        label.setObjectName('mayhemSubTitle')
        layout.addWidget(label)
        if not entries:
            empty = QLabel(self.tr('暂无数据'))
            empty.setObjectName('mayhemEmptyInline')
            layout.addWidget(empty)
        for entry in entries:
            layout.addWidget(MayhemOptionRow(entry, compact=True))
        return group
