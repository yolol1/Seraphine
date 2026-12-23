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
                             QFrame, QButtonGroup, QPushButton)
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
from app.lol.augment_recommender import (TIER_BY_ROUND, TIER_NAMES,
                                         augmentRecommender)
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
        self.currentTier = 'silver'
        self._tierManuallySelected = False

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

        self.tierTabsWidget = QWidget()
        self.tierTabsLayout = QHBoxLayout(self.tierTabsWidget)
        self.tierTabsLayout.setContentsMargins(0, 0, 0, 0)
        self.tierTabsLayout.setSpacing(6)
        self.tierButtonGroup = QButtonGroup(self)
        self.tierButtonGroup.setExclusive(True)
        self.tierButtons = {}
        for tier in TIER_NAMES:
            button = QPushButton(_TIER_LABELS[tier])
            button.setObjectName('mayhemTierTab')
            button.setProperty('tier', tier)
            button.setCheckable(True)
            button.clicked.connect(
                lambda checked=False, value=tier: self.__setTier(value))
            self.tierButtonGroup.addButton(button)
            self.tierButtons[tier] = button
            self.tierTabsLayout.addWidget(button)
        self.tierTabsLayout.addStretch()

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
        self.recommendListLayout = QVBoxLayout(self.recommendListWidget)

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

        # 强化卡片：标题、档位页签、已选强化、推荐列表
        self.augmentCardLayout.addLayout(self.augmentTitleRow)
        self.augmentCardLayout.addWidget(self.tierTabsWidget)
        self.augmentCardLayout.addSpacing(2)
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
        self.recommendListLayout.setSpacing(5)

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
        if region:
            self.region = region
        if tier:
            self.tier = tier
        self._tierManuallySelected = False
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

        try:
            if not getattr(opgg, 'apiSession', None) or opgg.apiSession.closed:
                await opgg.start()
            build = await opgg.getChampionBuild(
                region=self.region, mode='aram_mayhem',
                championId=championId, position='none', tier=self.tier)
            data = build['data']
            self.heroCard.updateData(data.get('summary'))
            self.buildSection.updateData(data.get('items'))
            self.allAugments = data.get('augments') or []
            self.__updateTierTabs()
            if not self.allAugments:
                self.__clearRecommendList()
                self.statusLabel.setText(
                    self.tr("OP.GG 暂未提供该英雄的强化数据"))
                return
            self.__chooseDefaultTier()
            self.statusLabel.setText("")
            self.__refreshRecommendations()
        except Exception as e:
            logger.warning(f"updateForChampion failed: {e}", TAG)
            self.buildSection.showError()
            self.statusLabel.setText(self.tr("强化数据加载失败，请点击刷新重试"))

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
            self.__chooseDefaultTier()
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

    def __updateTierTabs(self):
        for index, tier in enumerate(TIER_NAMES):
            group = self.allAugments[index] if index < len(self.allAugments) else []
            self.tierButtons[tier].setText(
                f'{_TIER_LABELS[tier]}  {len(group or [])}')

    def __offerTier(self):
        offer_set = set(self.offerIds or [])
        if not offer_set:
            return None
        for index, tier in enumerate(TIER_NAMES):
            group = self.allAugments[index] if index < len(self.allAugments) else []
            if any(isinstance(aug, dict) and aug.get('id') in offer_set
                   for aug in (group or [])):
                return tier
        return None

    def __chooseDefaultTier(self):
        if self._tierManuallySelected:
            self.tierButtons[self.currentTier].setChecked(True)
            return
        tier = self.__offerTier()
        if not tier:
            selected_count = min(len(self.selectedIds), len(TIER_BY_ROUND) - 1)
            tier = TIER_BY_ROUND[selected_count] if self.selectedIds else 'silver'
        self.__setTier(tier, user=False)

    def __setTier(self, tier, user=True):
        if tier not in self.tierButtons:
            return
        self.currentTier = tier
        if user:
            self._tierManuallySelected = True
        self.tierButtons[tier].setChecked(True)
        if self.allAugments:
            self.__refreshRecommendations()

    def __clearRecommendList(self):
        for i in reversed(range(self.recommendListLayout.count())):
            item = self.recommendListLayout.takeAt(i)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()

    def __refreshRecommendations(self):
        """重算当前强化档位的推荐列表。"""
        if not self.allAugments:
            return
        self.recommendations = augmentRecommender.recommend(
            selectedAugIds=self.selectedIds,
            allAugments=self.allAugments,
            offerAugIds=self.offerIds or None,
            tierOverride=None if self.offerIds else self.currentTier,
        )
        if self.offerIds:
            self.recommendations = [
                rec for rec in self.recommendations
                if rec.get('tier') == self.currentTier
            ]
        self.__renderRecommendList()

    def __renderRecommendList(self):
        """渲染推荐列表 UI."""
        self.__clearRecommendList()

        if not self.recommendations:
            self.statusLabel.setText(
                self.tr("当前档位没有可用推荐，请切换档位或刷新"))
            return
        self.statusLabel.setText("")

        selected_set = set(self.selectedIds)
        for idx, rec in enumerate(self.recommendations[:12]):
            is_selected = rec['aug']['id'] in selected_set
            bar = RecommendedAugmentBar(idx + 1, rec, is_selected)
            bar.clicked.connect(self.__onRecommendClicked)
            self.recommendListLayout.addWidget(bar)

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
        self._tierManuallySelected = False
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

        self.setFixedHeight(46)
        self.setCursor(Qt.PointingHandCursor)
        self.hBoxLayout = QHBoxLayout(self)
        self.hBoxLayout.setContentsMargins(8, 5, 10, 5)
        self.hBoxLayout.setSpacing(9)

        self.rankLabel = QLabel(f"#{rank}")
        self.rankLabel.setObjectName('augmentRank')
        self.rankLabel.setFixedWidth(26)
        self.rankLabel.setAlignment(Qt.AlignCenter)

        tier_colors = _TIER_COLORS.get(tier, _TIER_COLORS['silver'])
        border_color = tier_colors[0] if not isDarkTheme() else tier_colors[1]
        self.iconLabel = RoundedLabel(borderWidth=2, radius=3.0)
        self.iconLabel.setFixedSize(34, 34)
        self.iconLabel.borderColor = QColor(border_color)

        self.nameLayout = QVBoxLayout()
        self.nameLayout.setContentsMargins(0, 0, 0, 0)
        self.nameLayout.setSpacing(1)
        self.nameLabel = QLabel(aug.get('name', ''))
        self.nameLabel.setObjectName('augmentName')
        self.reasonLabel = QLabel(rec.get('reason', ''))
        self.reasonLabel.setObjectName('augmentReason')
        self.nameLayout.addWidget(self.nameLabel)
        if rec.get('reason'):
            self.nameLayout.addWidget(self.reasonLabel)

        self.statsLayout = QVBoxLayout()
        self.statsLayout.setContentsMargins(0, 0, 0, 0)
        self.statsLayout.setSpacing(0)
        self.pickLabel = QLabel(
            self.tr('登场') + f" {_percent(aug.get('pickRate')):.1f}%")
        self.pickLabel.setObjectName('augmentMetric')
        self.pickLabel.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.ratingLabel = QLabel(
            self.tr('评级') + f" {float(aug.get('winRate') or 0):.0f}")
        self.ratingLabel.setObjectName('augmentMetric')
        self.ratingLabel.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.statsLayout.addWidget(self.pickLabel)
        self.statsLayout.addWidget(self.ratingLabel)

        desc = aug.get('desc') or aug.get('tooltip') or ''
        if desc:
            import re
            desc = re.sub(r'<[^>]+>', '', desc)
            desc = re.sub(r'\s+', ' ', desc).strip()
            if desc:
                self.setToolTip(desc[:200])
                self.installEventFilter(ToolTipFilter(self, 200))

        self.__initLayout()
        self.__loadIcon(aug)

    def __initLayout(self):
        self.hBoxLayout.addWidget(self.rankLabel)
        self.hBoxLayout.addWidget(self.iconLabel)
        self.hBoxLayout.addLayout(self.nameLayout, stretch=1)
        self.hBoxLayout.addLayout(self.statsLayout)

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
