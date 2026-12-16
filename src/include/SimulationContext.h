#ifndef SIMULATIONCONTEXT_H_
#define SIMULATIONCONTEXT_H_
#define _USE_MATH_DEFINES // Enables access to the M_PI constant

#include <math.h>
#include "Log.h"

/// Shared numerical settings and runtime state used by a simulation and its coupled solvers.
struct SimulationContext {
    /// Finite-volume startup mode used by face-pressure initialization.
    int partidaVF;
    /// Relaxation factor for finite-volume velocity and mass-flow updates.
    double relaxVF;
    /// Relaxation factor used in the additional velocity-correction step.
    double relaxVFExpli;
    /// Relaxation factor applied to pressure corrections.
    double relaxVFPcor;
    double gravVF;
    /// Vertical Y parameter.
    double vertY;
    /// Pressure-correction iteration index.
    int iterPresCor;
    /// Time used by the finite-volume, porous and conduction solvers.
    double tempo;
    /// High-resolution convection scheme selector.
    int nvfHR;
    /// Holdup-advection scheme selector: 0 for upwind, 1 for CICSAM.
    int nvfHRHol;
    /// Selects deferred rather than implicit high-resolution corrections.
    int atrasaHR;
    int nxMH;
    int nyMH;
    int metodoAcopPV;
    double angY;
    double angX;
    double xmin;
    double xmax;
    double ymin;
    double ymax;
    /// Index of the cell with the largest centroid Y coordinate.
    int eleYmaxWall;
    /// Factor on the reference-density contribution to body forces.
    double mulFC;
    /// Weight of mesh-distortion corrections in face interpolation.
    double corrigeDistor;
    /// Residual aggregation selector: 0 for maximum, 1 for mean.
    int tipoRes;
    double cflG;
    int temInterface;
    /// Finite-volume restart request flag.
    int reiniciaVF;
    int aplicaVOF;
    /// Selects the body-force correction used in pressure interpolation.
    int correcForcCorp;
    int iliq;
    int igas;
    double centroX;
    double centroY;
    int nmaterialVF;
    int acop;
    /// Angular parameter for model coupling.
    double couplingAngle;
    /// Wall-temperature parameter.
    double wallTemperature;
    double tAmb;
    double vAmb;
    int amb;
    /// Production simulation time; synchronized with networkSimulationTime in network runs.
    double lixo5;
    int contador;
    /// Small-value tolerance used by numerical and phase-boundary checks.
    double localtiny;
    /// Void-fraction threshold used by condensation and mass-transfer controls.
    double CritCond;
    /// Superficial-velocity threshold for restarting fraction evolution.
    double CritDTMin;
    /// Number of property root solves that exhausted their iteration limit.
    int contaExit;
    /// Simulation time advanced by the network time-stepping loop.
    double lixo5R;
    double TmaxR;
    double RGOMax;
    /// Selects an isolated system or network execution.
    int chaverede;
    /// Network fluid-mode selector from the input configuration.
    int fluidoRede;
    /// Gas-lift ring-network mode flag.
    int chaveAnelGL;
    /// Parallel-branch network configuration flag.
    int chaveRedeParalela;
    int iterRede;
    /// Network restart request flag.
    int restartRede;
    double dtrede;
    double somaarea;
    /// Estimated total standard liquid flow used for initial branch-flow distribution.
    double somavaz;
    /// Estimated total standard gas flow used for initial branch-flow distribution.
    double somavazG;
    double relax;
    /// Enables transient network simulation.
    int chaveredeT;
    int iterRedeT;
    int qualRede;
    int qualTramo;
    int verificaTramo;
    /// Selects the network gas-liquid balance formulation.
    int tipoFluidoRedeGlob;
    /// Relative change of the network norm since its preceding evaluation.
    double erroRede;
    /// Network norm retained from its preceding evaluation.
    double norma0;
    /// Reference area used to scale network flow rates.
    double arearef;
    /// General thread-count parameter.
    int numthreads;
    /// Thread count used within the simulation solvers.
    int ntrd;
    /// Thread count used across internal networks.
    int ntrdGlob;
    /// Thread count used by the three-dimensional Poisson solver.
    int ntrd3DP;
    /// Property-evaluation mode; disabled while generating fluid minitables.
    int modoTransiente;
    /// Indicates that the configured simulation is transient.
    int simulaTransiente;
    /// Index of the active parametric-analysis case.
    int sequenciaAP;
    /// Number of branches represented by the context.
    int narq;
    /// Drift-flux model selector.
    int tipoModeloDrift;
    /// Selects the temporary Black-Oil formulation used by compositional network initialization.
    int blackOilTemp;
    /// Initializes the numerical controls and simulation state.
    SimulationContext() {
        partidaVF = 0;
        relaxVF = 0.7;
        relaxVFExpli = 0.9;
        relaxVFPcor = 0.1;
        gravVF = 9.82;
        vertY = 0;
        iterPresCor = 0;
        tempo = 0;
        nvfHR = 0;
        nvfHRHol = 1;
        atrasaHR = 1;
        nxMH = 0;
        nyMH = 0;
        metodoAcopPV = 0;
        angY = 0.;
        angX = 0.;
        xmin = 0;
        xmax = 0;
        ymin = 0;
        ymax = 0;
        eleYmaxWall = 0;
        mulFC = 1.;
        corrigeDistor = 0.;
        tipoRes = 0;
        cflG = 0.5;
        temInterface = 0;
        reiniciaVF = 0;
        aplicaVOF = 1;
        correcForcCorp = 1;
        iliq = 0;
        igas = 0;
        centroX = 0;
        centroY = 0;
        nmaterialVF = 0;
        acop = 0;
        couplingAngle = 0;
        wallTemperature = 0;
        tAmb = 0;
        vAmb = 0;
        amb = 0;
        lixo5 = 0;
        contador = 0;
        localtiny = 1e-9;
        CritCond = 1e-9;
        CritDTMin = 1e-5;
        contaExit = 0;
        lixo5R = 0;
        TmaxR = 0;
        RGOMax = 9400000.;
        chaverede = 0;
        fluidoRede = 1;
        chaveAnelGL = 0;
        chaveRedeParalela = 0;
        iterRede = 0;
        restartRede = 1;
        dtrede = 0;
        somaarea = 0;
        somavaz = 0;
        somavazG = 0;
        relax = 0.5;
        chaveredeT = 0;
        iterRedeT = 0;
        qualRede = -1;
        qualTramo = -1;
        verificaTramo = 0;
        tipoFluidoRedeGlob = 0;
        erroRede = 1000;
        norma0 = 10000;
        double MPI = 3.14159265359;
        arearef = 0.25 * MPI * (4 * 4) * 2.54 * 2.54 / 10000;
        numthreads = 1;
        ntrd = 1;
        ntrdGlob = 1;
        ntrd3DP = 1;
        modoTransiente = 0;
        simulaTransiente = 0;
        sequenciaAP = 0;
        narq = 1;
        tipoModeloDrift = 1;
        blackOilTemp = 0;
    }
    /// Assigns shared settings and runtime state from other.
    SimulationContext &operator=(SimulationContext &vtemp) {
        if (this != &vtemp) {
            partidaVF = vtemp.partidaVF;
            relaxVF = vtemp.relaxVF;
            relaxVFExpli = vtemp.relaxVFExpli;
            relaxVFPcor = vtemp.relaxVFPcor;
            gravVF = vtemp.gravVF;
            vertY = vtemp.vertY;
            iterPresCor = vtemp.iterPresCor;
            tempo = vtemp.tempo;
            nvfHR = vtemp.nvfHR;
            nvfHRHol = vtemp.nvfHRHol;
            atrasaHR = vtemp.atrasaHR;
            nxMH = vtemp.nxMH;
            nyMH = vtemp.nyMH;
            metodoAcopPV = vtemp.metodoAcopPV;
            angY = vtemp.angY;
            angX = vtemp.angX;
            xmin = vtemp.xmin;
            xmax = vtemp.xmax;
            ymin = vtemp.ymin;
            ymax = vtemp.ymax;
            eleYmaxWall = vtemp.eleYmaxWall;
            mulFC = vtemp.mulFC;
            corrigeDistor = vtemp.corrigeDistor;
            tipoRes = vtemp.tipoRes;
            cflG = vtemp.cflG;
            temInterface = vtemp.temInterface;
            reiniciaVF = vtemp.reiniciaVF;
            aplicaVOF = vtemp.aplicaVOF;
            correcForcCorp = vtemp.correcForcCorp;
            iliq = vtemp.iliq;
            igas = vtemp.igas;
            centroX = vtemp.centroX;
            centroY = vtemp.centroY;
            nmaterialVF = vtemp.nmaterialVF;
            acop = vtemp.acop;
            couplingAngle = vtemp.couplingAngle;
            wallTemperature = vtemp.wallTemperature;
            tAmb = vtemp.tAmb;
            vAmb = vtemp.vAmb;
            amb = vtemp.amb;
            lixo5 = vtemp.lixo5;
            contador = vtemp.contador;
            localtiny = vtemp.localtiny;
            CritCond = vtemp.CritCond;
            CritDTMin = vtemp.CritDTMin;
            contaExit = vtemp.contaExit;
            lixo5R = vtemp.lixo5R;
            TmaxR = vtemp.TmaxR;
            RGOMax = vtemp.RGOMax;
            chaverede = vtemp.chaverede;
            fluidoRede = vtemp.fluidoRede;
            chaveAnelGL = vtemp.chaveAnelGL;
            chaveRedeParalela = vtemp.chaveRedeParalela;
            iterRede = vtemp.iterRede;
            restartRede = vtemp.restartRede;
            dtrede = vtemp.dtrede;
            somaarea = vtemp.somaarea;
            somavaz = vtemp.somavaz;
            somavazG = vtemp.somavazG;
            relax = vtemp.relax;
            chaveredeT = vtemp.chaveredeT;
            iterRedeT = vtemp.iterRede;
            qualRede = vtemp.qualRede;
            qualTramo = vtemp.qualTramo;
            verificaTramo = vtemp.verificaTramo;
            tipoFluidoRedeGlob = vtemp.tipoFluidoRedeGlob;
            erroRede = vtemp.erroRede;
            norma0 = vtemp.norma0;
            arearef = vtemp.arearef;
            numthreads = vtemp.numthreads;
            ntrd = vtemp.ntrd;
            ntrdGlob = vtemp.ntrdGlob;
            ntrd3DP = vtemp.ntrd3DP;
            modoTransiente = vtemp.modoTransiente;
            simulaTransiente = vtemp.simulaTransiente;
            sequenciaAP = vtemp.sequenciaAP;
            narq = vtemp.narq;
            tipoModeloDrift = vtemp.tipoModeloDrift;
            blackOilTemp = vtemp.blackOilTemp;
        }
        return *this;
    }
};

#endif /* SIMULATIONCONTEXT_H_ */
