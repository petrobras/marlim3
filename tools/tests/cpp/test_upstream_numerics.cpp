#include "DynamicTablePolicy.h"
#include "FrictionTransition.h"

#include <cmath>
#include <cstdio>
#include <initializer_list>
#include <limits>

namespace {
int failures = 0;

void expectNear(double actual, double expected, const char *name) {
    if (!std::isfinite(actual) || std::fabs(actual - expected) > 1.e-5) {
        std::printf("FAIL %s: %.17g != %.17g\n", name, actual, expected);
        ++failures;
    }
}

void checkFrictionTransition() {
    expectNear(friction::transitionFanningFactor(2400., .02), 16. / 2400., "laminar endpoint");
    expectNear(friction::transitionFanningFactor(2800., .02), .75 * 16. / 2800. + .25 * .02, "lower transition");
    expectNear(friction::transitionFanningFactor(3200., .02), .0125, "transition midpoint");
    expectNear(friction::transitionFanningFactor(3600., .02), .25 * 16. / 3600. + .75 * .02, "upper transition");
    expectNear(friction::transitionFanningFactor(4000., .02), .02, "turbulent endpoint");
    expectNear(friction::transitionFanningFactor(5000., .03), .03, "turbulent factor preserved");
}

void checkMiniTablePolicy() {
    for (double increment : {-1., 0., 4.9, 5.})
        expectNear(fluidtables::minimumMiniTableIncrement(increment), 5., "minimum flash increment");
    expectNear(fluidtables::minimumMiniTableIncrement(10.), 10., "larger flash increment");
    expectNear(fluidtables::kDefaultMiniTableDelay, 1., "default mini-table delay");
}

}

int main() {
    checkFrictionTransition();
    checkMiniTablePolicy();
    return failures == 0 ? 0 : 1;
}
