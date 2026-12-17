#include "RootFindingSolvers.h"

#include "FerramentasNumericas.h"

namespace rootfinding {

int sign(double var) {
    if (var <= 0.)
        return -1;
    else
        return 1;
}

void reportIterationLimit(const char *message) {
    NumError(message);
}

}  // namespace rootfinding
