/*!
 * \file valvulaCalibrada.h
 * \brief Pressure-calibrated (IPO) gas lift valve: dome pressure at
 *        temperature, stem travel, and open fraction of the port.
 *
 * Added in the Marlim3-GLV fork. It replaces the body of
 * SProd::areaValvCali, which used a fixed bellows load rate, the bellows
 * radius in place of the ball radius, and a stem travel in inches inside an
 * area formula written in meters.
 *
 * Units follow the gasLiftSource documentation: pressures in psig,
 * temperatures in degrees Fahrenheit, load rate in psi/in, diameters in m.
 */
#ifndef VALVULACALIBRADA_H_
#define VALVULACALIBRADA_H_

/// Temperature models for the dome pressure (key modeloTemperaturaDomo).
enum ModeloTempDomo {
    MODELO_TEMP_ORIGINAL = 0,  ///< Marlim3 original: gas law to 80 F, then 1 + 0.00215 (T - 80)
    MODELO_TEMP_WINKLER_EADS = 1,  ///< Winkler and Eads (1989), SPE 18871, Eqs. 1 to 3
    MODELO_TEMP_LINEAR = 2  ///< Straight line: Pd(T) = Pd(Tcal) + slope (T - Tcal)
};

/// Dome pressure at which the load rate line is evaluated (key baseTaxaCarga).
enum BaseTaxaCarga {
    BASE_TAXA_CALIBRACAO = 0,  ///< Dome pressure at the calibration (test rack) temperature
    BASE_TAXA_VALVULA = 1  ///< Dome pressure at the valve temperature
};

/// Inputs of one pressure-calibrated gas lift valve.
struct ParamValvulaCalibrada {
    double pcal;          ///< Test rack opening pressure, psig (tubing pressure = 0 psig)
    double tcal;          ///< Test rack temperature, F
    double razao;         ///< R = port area / bellows effective area
    double dporta;        ///< Port diameter, m
    double desfera;       ///< Ball diameter, m (<= 0 means port diameter + 0.062 in)
    double taxaCarga;     ///< Load rate at zero dome pressure, psi/in
    double incTaxaCarga;  ///< Change of load rate with dome pressure, (psi/in)/psi
    int baseTaxaCarga;    ///< BaseTaxaCarga
    int modeloTemp;       ///< ModeloTempDomo
    double incTemp;       ///< Slope of the linear temperature model, psi/F
};

/// Ball diameter used by the model, m (applies the default when desfera <= 0).
double diametroEsferaVGL(const ParamValvulaCalibrada& v);

/// Dome pressure at the test rack temperature, psig: pcal (1 - R).
double pressaoDomoCalibracaoVGL(const ParamValvulaCalibrada& v);

/// Dome pressure at valve temperature tempF, psig, from the selected model.
double pressaoDomoVGL(const ParamValvulaCalibrada& v, double tempF);

/// Load rate of the bellows assembly, psi/in, at the dome pressure set by baseTaxaCarga.
double taxaCargaVGL(const ParamValvulaCalibrada& v, double tempF);

/// Stem travel, in (negative or zero means closed).
/// pvo: injection (casing) pressure at the valve, psig; pt: tubing pressure, psig.
double cursoHasteVGL(const ParamValvulaCalibrada& v, double pvo, double pt, double tempF);

/// Flow area between ball and seat for a stem travel xm (m), capped at the port area, m2.
/// Lateral area of the frustum of a cone from the seat edge to the ball center
/// (Takacs 2005, Gas Lift Manual, Sec. 3.2.4.2.5, Fig. 3-18).
double areaFrustoVGL(double dporta, double desfera, double xm);

/// Open fraction of the port area, 0 to 1.
double aberturaVGLCalibrada(const ParamValvulaCalibrada& v, double pvo, double pt, double tempF);

#endif /* VALVULACALIBRADA_H_ */
