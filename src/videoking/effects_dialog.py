"""VLC-style Adjustments and Effects dialog (10-band Audio Equalizer & Video Colors)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .vlc_engine import VLCEngine


def _format_freq(hz: float) -> str:
    if hz >= 1000:
        khz = hz / 1000.0
        return f"{int(khz)}k" if khz.is_integer() else f"{khz:.1f}k"
    return f"{int(hz)}"


class EffectsDialog(QDialog):
    """10-band Audio Equalizer, Video Color, and Track Synchronization dialog."""

    def __init__(
        self,
        engine: VLCEngine,
        initial_tab: int = 0,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Adjustments and Effects")
        self.resize(540, 340)
        self.engine = engine
        self._updating_sliders = False

        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        tabs = self.tabs
        layout.addWidget(tabs)

        # --- Tab 1: 10-Band Audio Equalizer ---
        audio_tab = QWidget()
        audio_layout = QVBoxLayout(audio_tab)

        top_eq_row = QHBoxLayout()
        self.eq_enable = QCheckBox("Enable")
        self.eq_preset = QComboBox()
        self.eq_preset.addItems(self.engine.get_eq_presets())
        self.eq_enable.toggled.connect(self._on_eq_slider_changed)
        self.eq_preset.currentIndexChanged.connect(self._on_preset_selected)
        top_eq_row.addWidget(self.eq_enable)
        top_eq_row.addStretch(1)
        top_eq_row.addWidget(QLabel("Preset:"))
        top_eq_row.addWidget(self.eq_preset)
        audio_layout.addLayout(top_eq_row)

        # Vertical sliders: Preamp + 10 frequency bands (-20.0 to +20.0 dB, scaled x10)
        sliders_row = QHBoxLayout()
        sliders_row.setSpacing(10)

        self.preamp_slider, preamp_col = self._make_eq_column("Preamp")
        self.preamp_slider.valueChanged.connect(self._on_eq_slider_changed)
        sliders_row.addLayout(preamp_col)

        self.band_sliders: list[QSlider] = []
        for freq in self.engine.get_eq_band_frequencies():
            slider, col = self._make_eq_column(_format_freq(freq))
            slider.valueChanged.connect(self._on_eq_slider_changed)
            self.band_sliders.append(slider)
            sliders_row.addLayout(col)

        audio_layout.addLayout(sliders_row, 1)
        tabs.addTab(audio_tab, "Audio Effects")

        # --- Tab 2: Video Adjustments ---
        video_tab = QWidget()
        video_layout = QFormLayout(video_tab)
        self.vid_enable = QCheckBox("Image Adjust")
        self.brightness = self._make_h_slider(0, 200, 100)
        self.contrast = self._make_h_slider(0, 200, 100)
        self.saturation = self._make_h_slider(0, 300, 100)

        self.vid_enable.toggled.connect(self._on_video_changed)
        for s in (self.brightness, self.contrast, self.saturation):
            s.valueChanged.connect(self._on_video_changed)

        video_layout.addRow(self.vid_enable)
        video_layout.addRow("Brightness:", self.brightness)
        video_layout.addRow("Contrast:", self.contrast)
        video_layout.addRow("Saturation:", self.saturation)
        tabs.addTab(video_tab, "Video Effects")

        # --- Tab 3: Track Synchronization ---
        sync_tab = QWidget()
        sync_layout = QFormLayout(sync_tab)
        self.audio_delay_spin = QDoubleSpinBox()
        self.audio_delay_spin.setRange(-30.0, 30.0)
        self.audio_delay_spin.setSingleStep(0.1)
        self.audio_delay_spin.setSuffix(" s")
        self.audio_delay_spin.setValue(self.engine.get_audio_delay_ms() / 1000.0)
        self.audio_delay_spin.valueChanged.connect(
            lambda v: self.engine.set_audio_delay_ms(int(round(v * 1000)))
        )

        self.sub_delay_spin = QDoubleSpinBox()
        self.sub_delay_spin.setRange(-30.0, 30.0)
        self.sub_delay_spin.setSingleStep(0.1)
        self.sub_delay_spin.setSuffix(" s")
        self.sub_delay_spin.setValue(self.engine.get_subtitle_delay_ms() / 1000.0)
        self.sub_delay_spin.valueChanged.connect(
            lambda v: self.engine.set_subtitle_delay_ms(int(round(v * 1000)))
        )

        sync_layout.addRow("Audio track synchronization:", self.audio_delay_spin)
        sync_layout.addRow("Subtitle track synchronization:", self.sub_delay_spin)
        tabs.addTab(sync_tab, "Synchronization")

        if 0 <= initial_tab < tabs.count():
            tabs.setCurrentIndex(initial_tab)

        # Bottom close button
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    @staticmethod
    def _make_eq_column(label_text: str) -> tuple[QSlider, QVBoxLayout]:
        col = QVBoxLayout()
        col.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        slider = QSlider(Qt.Orientation.Vertical)
        slider.setRange(-200, 200)  # -20.0 dB to +20.0 dB
        slider.setValue(0)
        slider.setTickPosition(QSlider.TickPosition.TicksBothSides)
        slider.setTickInterval(100)
        lbl = QLabel(label_text)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet("font-size: 10px; color: #b8b8c6;")
        col.addWidget(slider, 1, Qt.AlignmentFlag.AlignHCenter)
        col.addWidget(lbl)
        return slider, col

    @staticmethod
    def _make_h_slider(minimum: int, maximum: int, value: int) -> QSlider:
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(minimum, maximum)
        s.setValue(value)
        return s

    def _on_preset_selected(self, idx: int) -> None:
        self.engine.apply_eq_preset(idx)
        preamp, amps = self.engine.get_eq_bands()
        self._updating_sliders = True
        self.preamp_slider.setValue(int(round(preamp * 10)))
        for slider, amp in zip(self.band_sliders, amps):
            slider.setValue(int(round(amp * 10)))
        self._updating_sliders = False
        if not self.eq_enable.isChecked():
            self.engine.set_eq_values(False, preamp, amps)

    def _on_eq_slider_changed(self) -> None:
        if self._updating_sliders:
            return
        preamp = self.preamp_slider.value() / 10.0
        amps = [s.value() / 10.0 for s in self.band_sliders]
        self.engine.set_eq_values(self.eq_enable.isChecked(), preamp, amps)

    def _on_video_changed(self) -> None:
        self.engine.set_video_adjust(
            enabled=self.vid_enable.isChecked(),
            brightness=self.brightness.value() / 100.0,
            contrast=self.contrast.value() / 100.0,
            saturation=self.saturation.value() / 100.0,
        )
