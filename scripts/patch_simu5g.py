"""Install the maintained trace hook into a private Simu5G v1.3.0 checkout."""

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
source = Path(sys.argv[1]) / "src/stack/phy/ChannelModel/LteRealisticChannelModel.cc"
text = source.read_text()


def replace_once(before, after):
    global text
    if text.count(before) != 1:
        raise SystemExit(f"Simu5G hook mismatch: {before}")
    text = text.replace(before, after, 1)


def hook(label, tx, rx, carrier, power):
    return f'''networksim::attenuation("{label}",
            getSimulation()->getModule(binder_->getOmnetId({tx}))->getFullName(),
            getSimulation()->getModule(binder_->getOmnetId({rx}))->getFullName(),
            std::llround({carrier} * 1e9), simTime().inUnit(SIMTIME_NS), {power})'''


include = '#include "TraceHook.h"'
if include not in text:
    old = """    if ((lteInfo->getFrameType() == FEEDBACKPKT))
        attenuation = getAttenuation(ueId, UL, coord, cqiDl); // dB
    else
        attenuation = getAttenuation(ueId, dir, coord, cqiDl); // dB"""
    if text.count(old) != 2:
        raise SystemExit("Simu5G desired path hooks did not match")
    parts = text.split(old)
    text = parts[0]
    for label, continuation in zip(("sinr", "rsrp"), parts[1:]):
        event = hook(label, "dir == DL ? eNbId : ueId", "dir == DL ? ueId : eNbId",
                     "carrierFrequency_", "recvPower")
        text += f"    if (networksim::traceFile())\n        attenuation = {event};\n    else\n" + old + continuation
    replace_once("att = interfChanModel->getAttenuation(ueId, UL, coord, isCqi);",
                 'att = networksim::traceFile() ? '
                 + hook("dl_interference", "id", "ueId", "carrierFrequency", "(*it)->txPwr")
                 + ' : interfChanModel->getAttenuation(ueId, UL, coord, isCqi);')
    old_ul = "double att = getAttenuation(ueId, UL, ueCoord, false);"
    if text.count(old_ul) != 2:
        raise SystemExit("Simu5G uplink interference hooks did not match")
    text = text.replace(old_ul, "double att = networksim::traceFile() ? "
                        + hook("ul_interference", "ueId", "eNbId", "carrierFrequency_", "txPwr")
                        + " : getAttenuation(ueId, UL, ueCoord, false);")
    text = include + "\n" + text
    source.write_text(text)
for name in ("TraceHook.h", "TraceTable.h"):
    shutil.copyfile(ROOT / "native" / name, source.with_name(name))
