from __future__ import annotations

import csv
import ctypes
import math
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import experimental_precision as experiment

ROOT = experiment.ROOT
CC = Path(os.environ.get(
    "CC", r"C:\ProgramData\MATLAB\SupportPackages\R2026b\3P.instrset\mingw_w64.instrset\bin\gcc.exe"
))
H = ("1", "3", "5", "7", "9")


class CompInput(ctypes.Structure):
    _fields_ = [("c", ctypes.c_double * 5), ("w", ctypes.c_double),
                ("z", ctypes.c_double), ("ta", ctypes.c_double), ("tr", ctypes.c_double),
                ("mode", ctypes.c_int), ("valid", ctypes.c_bool), ("available", ctypes.c_bool)]


class Complex(ctypes.Structure):
    _fields_ = [("real", ctypes.c_double), ("imag", ctypes.c_double)]


class CompOutput(ctypes.Structure):
    _fields_ = [("u", Complex * 5)]


class ScaleInput(ctypes.Structure):
    _fields_ = [("c", ctypes.c_double * 5), ("re", ctypes.c_double * 5),
                ("im", ctypes.c_double * 5), ("w", ctypes.c_double),
                ("z", ctypes.c_double), ("rp", ctypes.c_double),
                ("speed", ctypes.c_double), ("accel", ctypes.c_double),
                ("ta", ctypes.c_double), ("tr", ctypes.c_double),
                ("margin", ctypes.c_double), ("mode", ctypes.c_int),
                ("valid", ctypes.c_bool), ("c_available", ctypes.c_bool),
                ("u_available", ctypes.c_bool)]


class ScaleOutput(ctypes.Structure):
    _fields_ = [("gain", ctypes.c_double), ("bounds", ctypes.c_double * 4),
                ("limits", ctypes.c_double * 4)]


class WaveInput(ctypes.Structure):
    _fields_ = [("re", ctypes.c_double * 5), ("im", ctypes.c_double * 5),
                ("a", ctypes.c_double), ("phi", ctypes.c_double), ("w", ctypes.c_double),
                ("elapsed", ctypes.c_double), ("gain", ctypes.c_double),
                ("z", ctypes.c_double), ("ramp_time", ctypes.c_double),
                ("mode", ctypes.c_int), ("valid", ctypes.c_bool),
                ("u_available", ctypes.c_bool), ("gain_available", ctypes.c_bool)]


class WaveOutput(ctypes.Structure):
    _fields_ = [("raw", ctypes.c_double), ("ramp", ctypes.c_double)]


def f32(value: float) -> float:
    return ctypes.c_float(value).value


class PrecisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory(prefix="stage8b-precision-")
        temp = Path(cls.temp.name)
        sources = experiment.generate(temp)
        library = temp / "precision.dll"
        env = os.environ.copy()
        env["PATH"] = str(CC.parent) + os.pathsep + env.get("PATH", "")
        subprocess.run(
            [str(CC), "-std=c11", "-O2", "-fno-fast-math", "-ffp-contract=off",
             "-Wall", "-Wextra", "-Werror", "-pedantic", "-shared",
             *(str(p) for p in sources if p.suffix == ".c"), "-o", str(library), "-lm"],
            env=env, check=True,
        )
        cls.lib = ctypes.CDLL(str(library))
        cls.comp = cls.lib.actuator_compensation_evaluate
        cls.comp.argtypes = [ctypes.POINTER(CompInput), ctypes.POINTER(CompOutput)]
        cls.scale = cls.lib.excitation_scaling_evaluate
        cls.scale.argtypes = [ctypes.POINTER(ScaleInput), ctypes.POINTER(ScaleOutput)]
        cls.wave = cls.lib.fourier_command_evaluate
        cls.wave.argtypes = [ctypes.POINTER(WaveInput), ctypes.POINTER(WaveOutput)]

    @classmethod
    def tearDownClass(cls) -> None:
        if os.name == "nt":
            import _ctypes
            _ctypes.FreeLibrary(cls.lib._handle)
        cls.temp.cleanup()

    def test_compensation_both_input_domains(self) -> None:
        maximum = [0.0, 0.0]
        count = 0
        with (ROOT / "validation" / "actuator_compensation" / "matlab_reference.csv").open(newline="") as stream:
            for row in csv.DictReader(stream):
                for narrow in (False, True):
                    conv = f32 if narrow else float
                    c = (ctypes.c_double * 5)(*(conv(float(row["c" + h])) for h in H))
                    item = CompInput(c, conv(float(row["frequency_rad_s"])),
                                     conv(float(row["stroke_mm"])), conv(float(row["tauA_s"])),
                                     conv(float(row["tauR_s"])), int(row["mode"]),
                                     bool(int(row["valid"])), True)
                    out = CompOutput()
                    status = self.comp(ctypes.byref(item), ctypes.byref(out))
                    self.assertIn(status, (0, 1, 2, 3, 4))
                    for i, harmonic in enumerate(H):
                        prefix = "q" if narrow else ""
                        for got, name in ((out.u[i].real, "re"), (out.u[i].imag, "im")):
                            maximum[narrow] = max(maximum[narrow], abs(got - float(row[prefix + name + harmonic])))
                count += 1
        print("binary64 compensation", count, "max original/narrowed", maximum)
        self.assertLess(max(maximum), 1e-12)

    def test_scaling_both_input_domains(self) -> None:
        maximum = [0.0, 0.0]
        count = 0
        with (ROOT / "validation" / "excitation_scaling" / "matlab_reference.csv").open(newline="") as stream:
            for row in csv.DictReader(stream):
                for narrow in (False, True):
                    conv = f32 if narrow else float
                    c = (ctypes.c_double * 5)(*(conv(float(row["c" + h])) for h in H))
                    w, z = conv(float(row["frequency_rad_s"])), conv(float(row["stroke_mm"]))
                    ta, tr = conv(float(row["tauA_s"])), conv(float(row["tauR_s"]))
                    mode, valid = int(row["mode"]), bool(int(row["valid"]))
                    comp = CompOutput()
                    status = self.comp(ctypes.byref(CompInput(c, w, z, ta, tr, mode, valid, True)),
                                       ctypes.byref(comp))
                    self.assertIn(status, (0, 1, 2, 3, 4))
                    reals = (ctypes.c_double * 5)(*(x.real for x in comp.u))
                    imags = (ctypes.c_double * 5)(*(x.imag for x in comp.u))
                    item = ScaleInput(c, reals, imags, w, z, conv(6.366197723675814),
                                      conv(20), conv(314.15926535897927), ta, tr, conv(0.98),
                                      mode, valid, True, True)
                    out = ScaleOutput()
                    scale_status = self.scale(ctypes.byref(item), ctypes.byref(out))
                    self.assertIn(scale_status, (0, 1, 2, 3, 4))
                    maximum[narrow] = max(maximum[narrow], abs(out.gain - float(row["qgain" if narrow else "gain"])))
                count += 1
        print("binary64 scaling", count, "max original/narrowed", maximum)
        self.assertLess(max(maximum), 1e-11)

    def test_waveform_both_input_domains(self) -> None:
        maximum = [0.0, 0.0]
        count = 0
        with (ROOT / "validation" / "fourier_command" / "matlab_reference.csv").open(newline="") as stream:
            for row in csv.DictReader(stream):
                for narrow in (False, True):
                    conv = f32 if narrow else float
                    reals = (ctypes.c_double * 5)(*(conv(float(row["re" + h])) for h in H))
                    imags = (ctypes.c_double * 5)(*(conv(float(row["im" + h])) for h in H))
                    item = WaveInput(reals, imags, *(conv(float(row[name])) for name in
                        ("amplitude", "phase", "frequency", "elapsed")),
                        conv(float(row["qgain" if narrow else "gain"])),
                        conv(float(row["stroke"])), conv(float(row["ramp_time"])),
                        int(row["mode"]), bool(int(row["valid"])), True, True)
                    out = WaveOutput()
                    status = self.wave(ctypes.byref(item), ctypes.byref(out))
                    self.assertIn(status, (0, 1, 2, 3, 4))
                    maximum[narrow] = max(maximum[narrow], abs(out.raw - float(row["qraw" if narrow else "raw"])))
                count += 1
        print("binary64 waveform", count, "max original/narrowed", maximum)
        self.assertLess(max(maximum), 1e-11)


if __name__ == "__main__":
    unittest.main()
