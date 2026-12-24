"""
OPGG 窗口海克斯辅助页。

在 ARAM Mayhem 游戏进行中, 根据当前英雄 + 已选强化 + (若可得) 当前 offer,
结合 OPGG 登场率/评级分与搭配协同规则, 显示强化选择优先级推荐。

由于 Live Client API 不暴露 ARAM Mayhem 强化数据, 已选强化需手动点击推荐项标记。
"""

import asyncio

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                             QFrame)
from qasync import asyncSlot

from app.common.logger import logger
from app.common.icons import Icon
from app.common.qfluentwidgets import (SmoothScrollArea, isDarkTheme,
                                       ToolTipFilter, ToolTipPosition,
                                       PushButton, TransparentToolButton)
from app.common.style_sheet import StyleSheet
from app.components.champion_icon_widget import RoundedLabel
from app.lol.connector import connector
from app.lol.opgg import opgg
from app.lol.static_data import safeGetAugmentIcon, safeGetAugmentName
from app.lol.augment_recommender import TIER_NAMES, augmentRecommender
from app.view.opgg_mayhem_widgets import MayhemBuildSection, MayhemHeroCard

TAG = "HextechAssist"

_TIER_COLORS = {
    'silver': ('#9E9E9E', '#BDBDBD'),
    'gold': ('#FFC107', '#FFD54F'),
    'prismatic': ('#E040FB', '#FF80AB'),
}

_TIER_LABELS = {
    'silver': '银色',
    'gold': '金色',
    'prismatic': '棱彩',
}


def _percent(value):
    try:
        value = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return value if value > 1 else value * 100


class HextechAssistInterface(QFrame):
    """海克斯辅助页: 已选强化 + 推荐列表"""

    def __init__(self, parent=None):
        super().__init__(parent=parent)
        self.championId = None
        self.allAugments = []  # opgg 三档输出 [[silver...], [gold...], [prismatic...]]
        self.selectedIds = []
        self.offerIds = []
        self.recommendations = []
        self.region = 'global'
        self.tier = 'all'
        self._loadGeneration = 0

        self.vBoxLayout = QVBoxLayout(self)
        self.scrollArea = SmoothScrollArea()
        self.scrollWidget = QWidget()
        self.scrollLayout = QVBoxLayout()

        self.heroCard = MayhemHeroCard()
        self.buildSection = MayhemBuildSection()

        # 强化卡片
        self.augmentCard = QFrame()
        self.augmentCard.setObjectName('mayhemCard')
        self.augmentCardLayout = QVBoxLayout(self.augmentCard)
        self.augmentCardLayout.setContentsMargins(14, 12, 14, 12)
        self.augmentCardLayout.setSpacing(8)

        self.augmentTitleRow = QHBoxLayout()
        self.recommendSectionLabel = QLabel(self.tr("海克斯强化"))
        self.recommendSectionLabel.setObjectName('mayhemCardTitle')
        self.recommendHintLabel = QLabel(self.tr("点击条目标记已选"))
        self.recommendHintLabel.setObjectName('mayhemCardMeta')
        self.augmentTitleRow.addWidget(self.recommendSectionLabel)
        self.augmentTitleRow.addStretch()
        self.augmentTitleRow.addWidget(self.recommendHintLabel)

        # 已选强化区
        self.selectedHeader = QHBoxLayout()
        self.selectedSectionLabel = QLabel(self.tr("已选强化"))
        self.selectedSectionLabel.setObjectName("sectionLabel")
        self.clearSelectedButton = TransparentToolButton(Icon.DELETE)
        self.clearSelectedButton.setFixedSize(22, 22)
        self.clearSelectedButton.setToolTip(self.tr("清空已选"))
        self.clearSelectedButton.setVisible(False)
        self.selectedHeader.addWidget(self.selectedSectionLabel)
        self.selectedHeader.addWidget(self.clearSelectedButton)
        self.selectedHeader.addStretch()

        self.selectedRow = QWidget()
        self.selectedRowLayout = QHBoxLayout(self.selectedRow)
        self.selectedIconLabels = []

        self.recommendListWidget = QWidget()
        self.recommendListLayout = QHBoxLayout(self.recommendListWidget)
        self.tierItemsLayouts = {}
        self.tierCountLabels = {}
        for tier in TIER_NAMES:
            column = QFrame()
            column.setObjectName('augmentTierColumn')
            columnLayout = QVBoxLayout(column)
            columnLayout.setContentsMargins(8, 8, 8, 8)
            columnLayout.setSpacing(6)

            titleRow = QHBoxLayout()
            titleRow.setContentsMargins(0, 0, 0, 0)
            title = QLabel(_TIER_LABELS[tier])
            title.setObjectName('augmentTierTitle')
            title.setProperty('tier', tier)
            countLabel = QLabel('0')
            countLabel.setObjectName('augmentTierCount')
            titleRow.addWidget(title)
            titleRow.addStretch()
            titleRow.addWidget(countLabel)
            columnLayout.addLayout(titleRow)

            itemsLayout = QVBoxLayout()
            itemsLayout.setContentsMargins(0, 0, 0, 0)
            itemsLayout.setSpacing(5)
            columnLayout.addLayout(itemsLayout)
            columnLayout.addStretch()
            self.tierItemsLayouts[tier] = itemsLayout
            self.tierCountLabels[tier] = countLabel
            self.recommendListLayout.addWidget(column, 1)

        # 状态/提示
        self.statusLabel = QLabel("")
        self.statusLabel.setObjectName("statusLabel")
        self.statusLabel.setAlignment(Qt.AlignCenter)

        # 刷新按钮
        self.refreshButton = PushButton(self.tr("刷新"))
        self.refreshButton.setFixedHeight(30)

        self.__initLayout()
        self.__connectSignals()
        StyleSheet.OPGG_HEXTECH_ASSIST_INTERFACE.apply(self)

    def __initLayout(self):
        self.scrollArea.setObjectName("scrollArea")
        self.scrollWidget.setObjectName("scrollWidget")
        self.scrollLayout.setAlignment(Qt.AlignTop)
        self.scrollWidget.setLayout(self.scrollLayout)
        self.scrollArea.setWidget(self.scrollWidget)
        self.scrollArea.setWidgetResizable(True)
        self.scrollArea.setViewportMargins(0, 0, 15, 0)
        self.scrollWidget.setContentsMargins(0, 0, 0, 0)
        self.vBoxLayout.setContentsMargins(0, 0, 0, 0)
        self.scrollLayout.setContentsMargins(0, 0, 0, 0)
        self.scrollLayout.setSpacing(10)

        # 已选强化行
        self.selectedRowLayout.setContentsMargins(0, 0, 0, 0)
        self.selectedRowLayout.setSpacing(4)
        for i in range(6):
            label = RoundedLabel(borderWidth=1, radius=3.0)
            label.setFixedSize(28, 28)
            label.setVisible(False)
            self.selectedIconLabels.append(label)
            self.selectedRowLayout.addWidget(label)
        self.selectedRowLayout.addStretch()

        # 强化卡片：标题、已选强化、三档并排推荐
        self.augmentCardLayout.addLayout(self.augmentTitleRow)
        self.augmentCardLayout.addLayout(self.selectedHeader)
        self.augmentCardLayout.addWidget(self.selectedRow)
        self.augmentCardLayout.addSpacing(2)
        self.augmentCardLayout.addWidget(self.recommendListWidget)
        self.augmentCardLayout.addWidget(self.statusLabel)

        # 组装
        self.scrollLayout.addWidget(self.heroCard)
        self.scrollLayout.addWidget(self.buildSection)
        self.scrollLayout.addWidget(self.augmentCard)
        self.scrollLayout.addStretch()

        self.recommendListLayout.setContentsMargins(0, 0, 0, 0)
        self.recommendListLayout.setSpacing(8)

        bottomBar = QHBoxLayout()
        bottomBar.setContentsMargins(0, 4, 0, 4)
        bottomBar.addStretch()
        bottomBar.addWidget(self.refreshButton)
        self.vBoxLayout.addWidget(self.scrollArea)
        self.vBoxLayout.addLayout(bottomBar)

    def __connectSignals(self):
        self.refreshButton.clicked.connect(self.__onRefreshClicked)
        self.clearSelectedButton.clicked.connect(self.__onClearSelected)

    @asyncSlot()
    async def __onRefreshClicked(self):
        await self.updateForChampion(
            self.championId, region=self.region, tier=self.tier)

    def __onClearSelected(self):
        self.selectedIds = []
        self.__updateSelectedRow()
        if self.allAugments:
            self.__refreshRecommendations()

    async def updateForChampion(self, championId, region=None, tier=None):
        """加载海克斯大乱斗专用出装与强化推荐。"""
        if not championId or championId <= 0:
            return
        self.championId = championId
        self._loadGeneration += 1
        generation = self._loadGeneration
        if region:
            self.region = region
        if tier:
            self.tier = tier
        self.allAugments = []
        self.__clearRecommendList()
        self.heroCard.setLoading()
        self.buildSection.showLoading()
        self.statusLabel.setText(self.tr("正在加载强化数据…"))

        try:
            icon_path = await connector.getChampionIcon(championId)
            name = connector.manager.getChampionNameById(championId)
            self.heroCard.setIdentity(name=name or '', icon=icon_path or '')
        except (AttributeError, TypeError, KeyError) as e:
            logger.debug(f"hextech champion info load skipped: {e}")

        last_error = None
        for attempt in range(2):
            try:
                if not getattr(opgg, 'apiSession', None) or opgg.apiSession.closed:
                    await opgg.start()
                build = await opgg.getChampionBuild(
                    region=self.region, mode='aram_mayhem',
                    championId=championId, position='none', tier=self.tier)
                if generation != self._loadGeneration:
                    return
                data = build['data']
                self.heroCard.updateData(data.get('summary'))
                self.buildSection.updateData(data.get('items'))
                self.allAugments = data.get('augments') or []
                self.__updateTierCounts()
                if not self.allAugments:
                    self.__clearRecommendList()
                    self.statusLabel.setText(
                        self.tr("OP.GG 暂未提供该英雄的强化数据"))
                    return
                self.statusLabel.setText("")
                self.__refreshRecommendations()
                return
            except Exception as e:
                if generation != self._loadGeneration:
                    return
                last_error = e
                if attempt == 0:
                    self.statusLabel.setText(self.tr("加载失败，正在自动重试…"))
                    await asyncio.sleep(0.35)

        logger.warning(f"updateForChampion failed: {last_error}", TAG)
        self.buildSection.showError()
        self.statusLabel.setText(self.tr("强化数据加载失败，请点击刷新重试"))

    def showWaitingForChampion(self):
        """进入海克斯选人页但当前英雄尚未出现时的稳定占位状态。"""
        self._loadGeneration += 1
        self.championId = None
        self.allAugments = []
        self.selectedIds = []
        self.offerIds = []
        self.recommendations = []
        self.__updateSelectedRow()
        self.__clearRecommendList()
        for label in self.tierCountLabels.values():
            label.setText('0')
        self.heroCard.setWaiting()
        self.buildSection.showWaiting()
        self.statusLabel.setText(self.tr('等待当前英雄出现…'))
        self.scrollArea.verticalScrollBar().setValue(0)

    def updateLiveState(self, liveData):
        """接收实时数据 (已选+offer), 刷新已选区和推荐列表.

        Args:
            liveData: {'selected': [augId...], 'offer': [augId...], 'round': int} 或 None
        """
        if not liveData:
            return
        self.selectedIds = liveData.get('selected') or []
        self.offerIds = liveData.get('offer') or []
        self.__updateSelectedRow()
        if self.allAugments:
            self.__refreshRecommendations()

    def __updateSelectedRow(self):
        """刷新已选强化图标行."""
        for label in self.selectedIconLabels:
            label.setVisible(False)

        async def _loadSelectedIcons():
            for i, aid in enumerate(self.selectedIds[:6]):
                if i >= len(self.selectedIconLabels):
                    break
                label = self.selectedIconLabels[i]
                label.setVisible(True)
                try:
                    icon = await safeGetAugmentIcon(aid)
                    if icon:
                        label.setPicture(icon)
                    name = await safeGetAugmentName(aid)
                    if name:
                        label.setToolTip(name)
                        label.installEventFilter(
                            ToolTipFilter(label, 0, ToolTipPosition.TOP))
                except (AttributeError, TypeError, KeyError) as e:
                    logger.debug(f"augment tooltip load skipped: {e}")

        try:
            asyncio.ensure_future(_loadSelectedIcons())
        except RuntimeError:
            pass

        count = len(self.selectedIds)
        self.selectedSectionLabel.setText(
            self.tr("已选强化") + f" ({count}/6)")
        self.clearSelectedButton.setVisible(count > 0)

    def __updateTierCounts(self):
        for index, tier in enumerate(TIER_NAMES):
            group = self.allAugments[index] if index < len(self.allAugments) else []
            self.tierCountLabels[tier].setText(str(len(group or [])))

    def __clearRecommendList(self):
        for layout in self.tierItemsLayouts.values():
            for i in reversed(range(layout.count())):
                item = layout.takeAt(i)
                if item.widget():
                    item.widget().hide()
                    item.widget().deleteLater()

    def __refreshRecommendations(self):
        """重算三档推荐，并在同一视图内并排展示。"""
        if not self.allAugments:
            return

        grouped = {tier: [] for tier in TIER_NAMES}
        if self.offerIds:
            recommendations = augmentRecommender.recommend(
                selectedAugIds=self.selectedIds,
                allAugments=self.allAugments,
                offerAugIds=self.offerIds,
            )
            for rec in recommendations:
                grouped.setdefault(rec.get('tier'), []).append(rec)
        else:
            for tier in TIER_NAMES:
                grouped[tier] = augmentRecommender.recommend(
                    selectedAugIds=self.selectedIds,
                    allAugments=self.allAugments,
                    tierOverride=tier,
                )

        self.recommendations = [
            rec for tier in TIER_NAMES for rec in grouped[tier]
        ]
        self.__renderRecommendList(grouped)

    def __renderRecommendList(self, grouped):
        """渲染推荐列表 UI."""
        self.__clearRecommendList()
        selected_set = set(self.selectedIds)
        rendered = 0
        for tier in TIER_NAMES:
            layout = self.tierItemsLayouts[tier]
            recommendations = grouped.get(tier, [])[:5]
            if not recommendations:
                empty = QLabel(
                    self.tr('本轮没有该档位') if self.offerIds
                    else self.tr('暂无推荐'))
                empty.setObjectName('augmentColumnEmpty')
                empty.setAlignment(Qt.AlignCenter)
                layout.addWidget(empty)
                continue
            for idx, rec in enumerate(recommendations):
                is_selected = rec['aug']['id'] in selected_set
                bar = RecommendedAugmentBar(idx + 1, rec, is_selected)
                bar.clicked.connect(self.__onRecommendClicked)
                layout.addWidget(bar)
                rendered += 1

        self.statusLabel.setText(
            '' if rendered else self.tr('当前没有可用的强化推荐'))

    def __onRecommendClicked(self, augId):
        """点击推荐项: 切换已选状态."""
        if augId in self.selectedIds:
            self.selectedIds.remove(augId)
        else:
            if len(self.selectedIds) >= 6:
                return
            self.selectedIds.append(augId)
        self.__updateSelectedRow()
        self.__refreshRecommendations()

    def clearState(self):
        """清空状态 (游戏结束时调用)."""
        self.selectedIds = []
        self.offerIds = []
        self.recommendations = []
        for label in self.selectedIconLabels:
            label.setVisible(False)
        self.__clearRecommendList()
        self.selectedSectionLabel.setText(self.tr("已选强化"))
        self.clearSelectedButton.setVisible(False)
        self.statusLabel.setText("")


class RecommendedAugmentBar(QFrame):
    """紧凑的强化推荐条目，可点击切换已选状态。"""
    clicked = pyqtSignal(int)

    def __init__(self, rank: int, rec: dict, isSelected: bool = False,
                 parent=None):
        super().__init__(parent)
        self.augId = rec['aug'].get('id')
        self.isSelected = isSelected
        self.setObjectName('recommendedAugmentBar')
        self.setProperty('selected', 'true' if isSelected else 'false')
        aug = rec['aug']
        tier = rec.get('tier', 'silver')

        self.setFixedHeight(54)
        self.setCursor(Qt.PointingHandCursor)
        self.hBoxLayout = QHBoxLayout(self)
        self.hBoxLayout.setContentsMargins(6, 5, 6, 5)
        self.hBoxLayout.setSpacing(5)

        self.rankLabel = QLabel(str(rank))
        self.rankLabel.setObjectName('augmentRank')
        self.rankLabel.setFixedWidth(16)
        self.rankLabel.setAlignment(Qt.AlignCenter)

        tier_colors = _TIER_COLORS.get(tier, _TIER_COLORS['silver'])
        border_color = tier_colors[0] if not isDarkTheme() else tier_colors[1]
        self.iconLabel = RoundedLabel(borderWidth=2, radius=3.0)
        self.iconLabel.setFixedSize(30, 30)
        self.iconLabel.borderColor = QColor(border_color)

        self.nameLayout = QVBoxLayout()
        self.nameLayout.setContentsMargins(0, 0, 0, 0)
        self.nameLayout.setSpacing(1)
        self.nameLabel = QLabel(aug.get('name', ''))
        self.nameLabel.setObjectName('augmentName')
        self.metaLabel = QLabel(
            self.tr('登场') + f" {_percent(aug.get('pickRate')):.1f}%"
            + '  ·  ' + self.tr('评级')
            + f" {float(aug.get('winRate') or 0):.0f}")
        self.metaLabel.setObjectName('augmentMetric')
        self.nameLayout.addWidget(self.nameLabel)
        self.nameLayout.addWidget(self.metaLabel)

        desc = aug.get('desc') or aug.get('tooltip') or ''
        if desc:
            import re
            desc = re.sub(r'<[^>]+>', '', desc)
            desc = re.sub(r'\s+', ' ', desc).strip()
            if desc:
                reason = rec.get('reason') or ''
                tooltip = f'{reason}\n{desc}' if reason else desc
                self.setToolTip(tooltip[:260])
                self.installEventFilter(ToolTipFilter(self, 200))

        self.__initLayout()
        self.__loadIcon(aug)

    def __initLayout(self):
        self.hBoxLayout.addWidget(self.rankLabel)
        self.hBoxLayout.addWidget(self.iconLabel)
        self.hBoxLayout.addLayout(self.nameLayout, stretch=1)

    def __loadIcon(self, aug):
        """异步加载强化图标."""
        aid = aug.get('id')
        icon = aug.get('icon')

        async def _load():
            try:
                if icon:
                    self.iconLabel.setPicture(icon)
                else:
                    local = await safeGetAugmentIcon(aid)
                    if local:
                        self.iconLabel.setPicture(local)
            except (AttributeError, TypeError, KeyError, ValueError) as e:
                logger.debug(f"augment icon load skipped: {e}")

        try:
            asyncio.ensure_future(_load())
        except RuntimeError:
            pass

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.augId)
        super().mousePressEvent(event)
