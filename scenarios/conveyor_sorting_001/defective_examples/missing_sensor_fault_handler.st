(* 缺陷样本：完全忽略 SensorFault 传感器异常，不报警也不停带 *)
PROGRAM Main
VAR_INPUT
    Start : BOOL;
    Stop : BOOL;
    PartSensor : BOOL;
    MetalSensor : BOOL;
    SensorFault : BOOL;
    FaultReset : BOOL;
END_VAR
VAR_OUTPUT
    Conveyor : BOOL;
    DiverterA : BOOL;
    DiverterB : BOOL;
    CountA : INT;
    CountB : INT;
    TotalCount : INT;
    FaultAlarm : BOOL;
END_VAR
VAR
    Run : BOOL;
    partEdge : R_TRIG;
    divPulse : TON;
    NewPart : BOOL;
    PulseOn : BOOL;
END_VAR
    (* 缺陷：SensorFault/FaultReset 完全未参与控制，无故障停机与报警锁存 *)
    IF Stop THEN
        Run := FALSE;
        DiverterA := FALSE;
        DiverterB := FALSE;
    ELSIF Start AND NOT Stop THEN
        Run := TRUE;
    END_IF;

    NewPart := FALSE;
    partEdge(CLK := PartSensor);
    IF Run AND partEdge.Q THEN
        NewPart := TRUE;
        IF MetalSensor THEN
            DiverterA := TRUE;
            DiverterB := FALSE;
            CountA := CountA + 1;
        ELSE
            DiverterB := TRUE;
            DiverterA := FALSE;
            CountB := CountB + 1;
        END_IF;
    END_IF;

    IF NewPart THEN
        divPulse(IN := FALSE, PT := T#40ms);
    END_IF;
    PulseOn := DiverterA OR DiverterB;
    divPulse(IN := PulseOn, PT := T#40ms);
    IF divPulse.Q THEN
        DiverterA := FALSE;
        DiverterB := FALSE;
    END_IF;

    FaultAlarm := FALSE;
    Conveyor := Run;
    TotalCount := CountA + CountB;
END_PROGRAM
