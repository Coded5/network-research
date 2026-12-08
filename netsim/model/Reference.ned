import inet.networklayer.configurator.ipv4.Ipv4NetworkConfigurator;
import inet.node.ethernet.Eth10G;
import inet.node.inet.Router;
import inet.node.inet.StandardHost;
import simu5g.common.binder.Binder;
import simu5g.common.carrierAggregation.CarrierAggregation;
import simu5g.nodes.NR.NRUe;
import simu5g.nodes.NR.gNodeB;
import simu5g.nodes.Upf;
import simu5g.world.radio.LteChannelControl;

network Reference
{
    parameters:
        int numCells;
        int numUes;
        bool handoverEnabled = default(false);
    submodules:
        channelControl: LteChannelControl;
        configurator: Ipv4NetworkConfigurator;
        binder: Binder;
        carrierAggregation: CarrierAggregation;
        server: StandardHost;
        router: Router;
        upf: Upf;
        anchor: Upf;
        gnb[numCells]: gNodeB;
        ue[numUes]: NRUe;
    connections allowunconnected:
        server.pppg++ <--> Eth10G <--> router.pppg++;
        router.pppg++ <--> Eth10G <--> upf.filterGate;
        upf.pppg++ <--> Eth10G <--> anchor.pppg++;
        for i=0..numCells-1 {
            anchor.pppg++ <--> Eth10G <--> gnb[i].ppp;
        }
        for i=0..numCells-1, for j=0..numCells-1 {
            gnb[i].x2++ <--> Eth10G <--> gnb[j].x2++ if handoverEnabled && i < j;
        }
}
