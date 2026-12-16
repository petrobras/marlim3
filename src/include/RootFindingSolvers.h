#ifndef ROOTFINDINGSOLVERS_H_
#define ROOTFINDINGSOLVERS_H_

#include <math.h>

#include <concepts>
#include <type_traits>

namespace rootfinding {

/// Callable accepting a double position and returning a value convertible to double.
template <typename Function>
concept ObjectiveFunction =
    std::invocable<Function, double> &&
    std::convertible_to<std::invoke_result_t<Function, double>, double>;

/// Transforms a residual into a value convertible to double.
template <typename Function>
concept ResidualMonitor = ObjectiveFunction<Function>;

/// Applies a positive sign when signSource >= 0, otherwise a negative sign.
/// \param a           Value whose absolute value is used.
/// \param b           Sign selector; +0.0 and -0.0 select the positive sign.
/// \return fabs(magnitude) with the selected sign.
[[nodiscard]] inline double SIGN(double a, double b) {
    return (b >= 0 ? 1.0 : -1.0) * fabs(a);
}

/// \param var    Value to inspect.
/// \return -1 when value <= 0, otherwise 1, including NaN.
[[nodiscard]] int sign(double var);

/// Reports iteration exhaustion through NumError, which logs the message and
/// terminates the application.
/// \param message  Text handed to NumError verbatim.
void reportIterationLimit(const char *message);

/// Bisects the interval using residual signs, for at most 100 iterations.
/// Stops when the half-width or residual magnitude is below 0.001.
/// \tparam Objective  Residual function; see the ObjectiveFunction concept.
/// \param a            First interval endpoint.
/// \param b            Second interval endpoint.
/// \param objective    Residual callable, evaluated at bracketLow and each midpoint.
/// \return Stopping midpoint, or the last midpoint when the iteration limit is reached.
template <ObjectiveFunction Objective>
[[nodiscard]] double bisect(double a, double b, Objective &&objective) {
    double u = objective(a);
    double e = b - a;
    double c;
    int maxit = 100;
    double delta = 0.001;
    double epsn = 0.001;
    double multFC = 0.5;

    for (int k = 1; k <= maxit; k++) {
        e = b - a;
        e *= 0.5;
        c = a + e;
        double w = objective(c);
        if (fabs(e) < delta || fabs(w) < epsn)
            return c;
        ((u > 0 && w < 0) || (u < 0 && w > 0)) ? (b = c) : (a = c, u = w);
    }
    return c;
}

/// Finds a root using Brent's method. Endpoint residuals with the same nonzero
/// sign select bisect. Iteration exhaustion calls reportIterationLimit.
/// \tparam Objective          Residual function; see the ObjectiveFunction concept.
/// \param x1                  Interval endpoint.
/// \param x2                  Interval endpoint.
/// \param objective           Residual callable; may update caller state.
/// \param tol                 Absolute component of the convergence tolerance.
/// \param epsn                Relative component of the convergence tolerance.
/// \param maxit               Iteration budget for Brent's loop.
/// \return Root estimate, or 1e10 if an initial endpoint residual exceeds 1e9 in magnitude.
template <ObjectiveFunction Objective>
[[nodiscard]] double zbrent(double x1, double x2, Objective &&objective, double tol, double epsn, int maxit) {
    double EPS = epsn;
    double a = x1;
    double b = x2;
    double c = x2;
    double fa = objective(a);
    double fb = objective(b);
    if (fabs(fa) > 1e9 || fabs(fb) > 1e9)
        return 1e10;
    double e = 0.;
    double d, fc, p, q, r, s, tol1, xm;

    if ((fa > 0.0 && fb > 0.0) || (fa < 0.0 && fb < 0.0)) {
        double val;
        val = bisect(x1, x2, objective);
        return val;
    } else {
        fc = fb;
        for (int iter = 0; iter < maxit; iter++) {
            if ((fb > 0.0 && fc > 0.0) || (fb < 0.0 && fc < 0.0)) {
                c = a;
                fc = fa;
                e = d = b - a;
            }
            if (fabs(fc) < fabs(fb)) {
                a = b;
                b = c;
                c = a;
                fa = fb;
                fb = fc;
                fc = fa;
            }
            tol1 = 2.0 * EPS * fabs(b) + 0.5 * tol;
            xm = 0.5 * (c - b);
            if (fabs(xm) <= tol1 || fb == 0.0)
                return b;
            if (fabs(e) >= tol1 && fabs(fa) > fabs(fb)) {
                s = fb / fa;
                if (a == c) {
                    p = 2.0 * xm * s;
                    q = 1.0 - s;
                } else {
                    q = fa / fc;
                    r = fb / fc;
                    p = s * (2.0 * xm * q * (q - r) - (b - a) * (r - 1.0));
                    q = (q - 1.0) * (r - 1.0) * (s - 1.0);
                }
                if (p > 0.0)
                    q = -q;
                p = fabs(p);
                double min1 = 3.0 * xm * q - fabs(tol1 * q);
                double min2 = fabs(e * q);
                if (2.0 * p < (min1 < min2 ? min1 : min2)) {
                    e = d;
                    d = p / q;
                } else {
                    d = xm;
                    e = d;
                }
            } else {
                d = xm;
                e = d;
            }
            a = b;
            fa = fb;
            if (fabs(d) > tol1)
                b += d;
            else
                b += SIGN(tol1, xm);
            fb = objective(b);
        }
        reportIterationLimit("Metodo Van Winjngaarden-Dekker-Brent para calcular zero de funcaoo atingiu maximo de iteracoes");
        return 0.0;
    }
}

/// Finds a root using Ridders' method with bracket adjustment.
/// Endpoint and best-point residuals are evaluated directly; midpoint and trial
/// residuals pass through monitor. Callbacks may update caller state.
/// \tparam Objective          Residual function; see the ObjectiveFunction concept.
/// \tparam Monitor            Residual post-processing; see ResidualMonitor.
/// \param x1                  Endpoint where the residual is expected negative.
/// \param x2                  Endpoint where the residual is expected positive.
/// \param objective           Residual callable.
/// \param monitor             Transforms midpoint and trial residuals.
/// \param revPerm             Not used by this solver.
/// \param minit               Three early returns require the zero-based iteration
///                            index to exceed this value; other exits are unaffected.
/// \return Best point found; 1e10 for an initial residual above 1e9 in magnitude or
///         iteration exhaustion, -1e10 when bracketing fails.
template <ObjectiveFunction Objective, ResidualMonitor Monitor>
[[nodiscard]] double zriddr(double x1, double x2, Objective &&objective, Monitor &&monitor,
              int revPerm, int minit) {
    double xacc = 1e-5;
    int maxit = 100;
    double fmin;
    double xmin;
    double fl;
    double fh;
    fl = objective(x1);
    fh = objective(x2);
    if (fabs(fl) > 1e9 || fabs(fh) > 1e9)
        return 1e10;
    if (fl >= 0.) {
        if (fl > 0.9e10) {
            x1 *= 0.9999;
            fl = objective(x1);
        } else {
            int konta = 0;
            while (konta < 100 && fl > 0.) {
                if (x2 < x1)
                    x1 *= 1.0001;
                else
                    x1 *= 0.999;
                fl = objective(x1);
                konta++;
            }
        }
    } else if (fh <= 0.) {
        if (fh < -0.9e10) {
            x2 *= 1.00001;
            fh = objective(x2);
        } else {
            int konta = 0;
            while (konta < 100 && fh < 0.) {
                if (x1 < x2)
                    x2 *= 1.0001;
                else
                    x2 *= 0.999;
                fh = objective(x2);
                konta++;
            }
        }
    }
    if (fabs(fh) < fabs(fl)) {
        fmin = fh;
        xmin = x2;
    } else {
        fmin = fl;
        xmin = x1;
    }
    if ((fl > 0.0 && fh < 0.0) || (fl < 0.0 && fh > 0.0)) {
        double xl = x1;
        double xh = x2;
        double ans = -1.e20;
        for (int j = 0; j < maxit; j++) {
            double xm = 0.5 * (xl + xh);
            double fm = monitor(objective(xm));
            if (fabs(fm) < fabs(fmin)) {
                fmin = fm;
                xmin = xm;
            }
            double s = sqrt(fm * fm - fl * fh);
            if (s == 0.0) {
                fmin = objective(xmin);
                if(j>minit)return xmin;
            }
            double xnew = xm + (xm - xl) * ((fl >= fh ? 1.0 : -1.0) * fm / s);
            if (fabs(xnew - ans) <= xacc) {
                fmin = objective(xmin);
                if(j>minit)return xmin;
            }
            ans = xnew;
            double fnew = monitor(objective(ans));
            if (fabs(fnew) < fabs(fmin)) {
                fmin = fnew;
                xmin = ans;
            }
            if (fabs(fnew) <= xacc) {
                fmin = objective(xmin);
                if(j>minit)return xmin;
            }
            if (SIGN(fm, fnew) != fm) {
                xl = xm;
                fl = fm;
                xh = ans;
                fh = fnew;
            } else if (SIGN(fl, fnew) != fl) {
                xh = ans;
                fh = fnew;
            } else if (SIGN(fh, fnew) != fh) {
                xl = ans;
                fl = fnew;
            } else
                return -1.e10;
            if (fabs(xh - xl) <= xacc) {
                fmin = objective(xmin);
                return xmin;
            }
        }
        return 1.e10;
    } else {
        if (fabs(fl) <= xacc) {
            return x1;
        }
        if (fabs(fh) <= xacc) {
            return x2;
        }
        return -1e10;
    }
}

}  // namespace rootfinding

#endif  // ROOTFINDINGSOLVERS_H_
