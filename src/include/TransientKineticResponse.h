#ifndef TRANSIENTKINETICRESPONSE_H_
#define TRANSIENTKINETICRESPONSE_H_

namespace sisprod::thermal::detail {

inline bool includesTransientKineticWork(int i, int lastCell, bool ordinaryAccessories,
                                       double chokeThroatArea, double chokeTubeArea) {
    constexpr double minimumOpenOutletAreaRatio = 0.6;
    if (i < 0 || i >= lastCell)
        return false;
    if (i == lastCell - 1)
        return chokeThroatArea > minimumOpenOutletAreaRatio * chokeTubeArea;
    return ordinaryAccessories;
}

} // namespace sisprod::thermal::detail

#endif // TRANSIENTKINETICRESPONSE_H_
