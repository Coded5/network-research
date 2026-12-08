#include "TraceTable.h"

int main()
{
    const char *file = "native-trace-fixture.csv";
    {
        std::ofstream out(file);
        out << "gnb[0],ue[0],3500000000,0,-80\n"
            << "gnb[0],ue[0],3500000000,10,-90\n"
            << "ue[0],gnb[0],3500000000,0,-81\n"
            << "ue[0],gnb[0],3500000000,10,-91\n";
    }
    TraceTable table(file);
    if (table.gain("gnb[0]", "ue[0]", 3500000000, 9) != -80 ||
        table.gain("gnb[0]", "ue[0]", 3500000000, 10) != -90 ||
        table.gain("ue[0]", "gnb[0]", 3500000000, 10) != -91)
        return 1;
    try {
        table.gain("gnb[0]", "ue[0]", 3500000000, 11);
        return 2;
    }
    catch (const std::runtime_error&) {}
    try {
        table.gain("gnb[0]", "ue[0]", 3500000001, 10);
        return 3;
    }
    catch (const std::runtime_error&) {}
}
