"""Install the maintained propagation and interference hooks into a private Simu5G v1.3.0 checkout."""

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
source = Path(sys.argv[1]) / "src/stack/phy/ChannelModel/LteRealisticChannelModel.cc"
original = source.read_text()
text = original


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

interference_include = '#include "Interference.h"'
if interference_include not in text:
    header = source.with_suffix(".h")
    declaration = header.read_text()
    before = "const RbMap& rbmap, std::vector<double> *interference);"
    old = "bool computeDownlinkInterference(MacNodeId eNbId, MacNodeId ueId, inet::Coord coord, bool isCqi, double carrierFrequency, " + before
    new = old.removesuffix(");") + ", bool networkSimData = false);"
    if declaration.count(old) == 1:
        declaration = declaration.replace(old, new, 1)
    elif declaration.count(new) != 1:
        raise SystemExit("Simu5G downlink interference declaration did not match")

    start = text.index("std::vector<double> LteRealisticChannelModel::getSINR(")
    end = text.index("std::vector<double> LteRealisticChannelModel::getRSRP(", start)
    prefix, sinr, suffix = text[:start], text[start:end], text[end:]

    def edit(block, before, after):
        if block.count(before) != 1:
            raise SystemExit(f"Simu5G interference hook mismatch: {before}")
        return block.replace(before, after, 1)

    sinr = edit(sinr, "    std::vector<double> snrVector;", """    const bool networkSimData = dir == DL && lteInfo->getFrameType() == DATAPKT;
    using networksim::InterferenceModel;
    const auto model = networkSimData ? networksim::interferenceModel() : InterferenceModel::Native;
    const auto timeNs = simTime().inUnit(SIMTIME_NS);
    double modelFadingDb = 0;
    if (networksim::usesFading(model)) {
        const double gain = networksim::linkFadingPower(
                model, num(eNbId), num(ueId), networksim::previousSlot(timeNs));
        modelFadingDb = 10 * std::log10(std::max(gain, 1e-100));
    }
    std::vector<double> snrVector;""")
    sinr = edit(sinr, """        fadingAttenuation = 0;
        // if fading is enabled
        if (fading_) {""", """        fadingAttenuation = modelFadingDb;
        // Explicit neighbor models start from the supplied large-scale gain.
        if (fading_ && (model == InterferenceModel::Native || model == InterferenceModel::Constant)) {""")
    sinr = edit(sinr, """    if (enableDownlinkInterference_ && dir == DL && lteInfo->getFrameType() != HANDOVERPKT) {
        computeDownlinkInterference(eNbId, ueId, ueCoord, (lteInfo->getFrameType() == FEEDBACKPKT), lteInfo->getCarrierFrequency(), rbmap, &multiCellInterference);""", """    if (model == InterferenceModel::Constant) {
        std::fill(multiCellInterference.begin(), multiCellInterference.end(), networksim::constantInterferenceW());
    }
    else if (enableDownlinkInterference_ && dir == DL && lteInfo->getFrameType() != HANDOVERPKT) {
        computeDownlinkInterference(eNbId, ueId, ueCoord, (lteInfo->getFrameType() == FEEDBACKPKT),
                lteInfo->getCarrierFrequency(), rbmap, &multiCellInterference, networkSimData);""")
    sinr = edit(sinr, "if (enableBackgroundCellInterference_) {",
                "if (enableBackgroundCellInterference_ && model == InterferenceModel::Native) {")
    sinr = edit(sinr, "if (enableExtCellInterference_ && dir == DL) {",
                "if (enableExtCellInterference_ && dir == DL && model == InterferenceModel::Native) {")
    sinr = edit(sinr, "    double sumSnr = 0.0;", """    const bool observe = networkSimData && networksim::recordsInterference();
    double sumInterferenceW = 0;
    double sumSinrDb = 0;
    double sumSnr = 0.0;""")
    sinr = edit(sinr,
        "        den = linearToDBm(bgCellInterference[i] + extCellInterference[i] + totN + multiCellInterference[i]);",
        """        den = model == InterferenceModel::Native
                ? linearToDBm(bgCellInterference[i] + extCellInterference[i] + totN + multiCellInterference[i])
                : 30 + 10 * std::log10(totN + multiCellInterference[i]);""")
    sinr = edit(sinr, """        snrVector[i] -= den;

        sumSnr""", """        snrVector[i] -= den;
        if (observe) {
            sumInterferenceW += bgCellInterference[i] + extCellInterference[i] + multiCellInterference[i];
            sumSinrDb = usedRBs ? networksim::addRatiosDb(sumSinrDb, snrVector[i]) : snrVector[i];
        }

        sumSnr""")
    sinr = edit(sinr, "    // emit SINR statistic", """    if (observe && usedRBs > 0) {
        networksim::recordInterference(timeNs,
                getSimulation()->getModule(binder_->getOmnetId(eNbId))->getFullName(),
                getSimulation()->getModule(binder_->getOmnetId(ueId))->getFullName(),
                usedRBs, sumInterferenceW, sumSinrDb);
    }

    // emit SINR statistic""")

    start = suffix.index("bool LteRealisticChannelModel::computeDownlinkInterference(")
    end = suffix.index("bool LteRealisticChannelModel::computeUplinkInterference(", start)
    downlink = suffix[start:end]
    downlink = edit(downlink, "std::vector<double> *interference)", "std::vector<double> *interference, bool networkSimData)")
    downlink = edit(downlink, "    int temp;", """    using networksim::InterferenceModel;
    const auto model = networkSimData ? networksim::interferenceModel() : InterferenceModel::Native;
    int temp;""")
    downlink = edit(downlink, """        else { // error computation. We need to check the slot occupation of the previous TTI
            for (unsigned int i = 0; i < numBands; i++) {""",
        """        else { // data decoding uses the occupation of the previous slot
            bool anyOccupied = false;
            if (model == InterferenceModel::Aggregate) {
                for (unsigned int i = 0; i < numBands && !anyOccupied; ++i)
                    anyOccupied = (*it)->mac->getDlPrevBandStatus(i) != 0;
            }
            const auto slot = networksim::previousSlot(simTime().inUnit(SIMTIME_NS));
            const double receivedW = dBmToLinear(txPwr - att)
                    * networksim::linkFadingPower(model, num(id), num(ueId), slot);
            for (unsigned int i = 0; i < numBands; i++) {""")
    downlink = edit(downlink, """                temp = (*it)->mac->getDlPrevBandStatus(i);
                if (temp != 0)
                    (*interference)[i] += dBmToLinear(txPwr - att); //(dBm-dB)=dBm""",
        """                const bool rbOccupied = (*it)->mac->getDlPrevBandStatus(i) != 0;
                temp = networksim::includesNeighbor(model, anyOccupied, rbOccupied);
                if (temp != 0)
                    (*interference)[i] += receivedW;""")
    text = interference_include + "\n" + prefix + sinr + suffix[:start] + downlink + suffix[end:]
    header.write_text(declaration)
beam_include = '#include "Beam.h"'
if beam_include in text and "nullptr) - antennaGainEnB_;" not in text:
    raise SystemExit("Simu5G has an older beam hook. Restore its channel model, then run make cpp again:\n"
                     f"git -C {sys.argv[1]} checkout -- src/stack/phy/ChannelModel")
if beam_include not in text:
    for marker, name in (("\n    //=============== END ANGULAR ATTENUATION =================\n",
                          "lteInfo->getFrameType() == DATAPKT ? getSimulation()->getModule(binder_->getOmnetId(ueId))->getFullName() : nullptr"),
                         ("\n    // =============== END ANGULAR ATTENUATION =================\n", "nullptr")):
        replace_once(marker, marker + f"""    if (dir == DL && networksim::beamModel() != networksim::BeamModel::None)
        recvPower += networksim::beamGainDb(num(eNbId), num(ueId), enbCoord, ueCoord,
                simTime().inUnit(SIMTIME_NS), {name}) - antennaGainEnB_;
""")
    txPwr = "txPwr = (*it)->txPwr - angularAtt - cableLoss_ + antennaGainEnB_ + antennaGainUe_;"
    replace_once(txPwr, txPwr + """
        if (networksim::beamModel() != networksim::BeamModel::None)
            txPwr += networksim::interfererBeamGainDb(num(id), interfChanModel->phy_->getCoord(), coord) - antennaGainEnB_;""")
    text = beam_include + "\n" + text
if text != original:
    source.write_text(text)
for name in ("TraceHook.h", "TraceTable.h", "Interference.h", "Beam.h"):
    shutil.copyfile(ROOT / "native" / name, source.with_name(name))
