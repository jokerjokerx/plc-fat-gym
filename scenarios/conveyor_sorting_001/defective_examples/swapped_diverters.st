(* 缺陷样本：金属/非金属分类反接，推杆与计数类别互换 *)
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
    IF SensorFault THEN
        Run := FALSE;
        FaultAlarm := TRUE;
        DiverterA := FALSE;
        DiverterB := FALSE;
    ELSIF FaultReset THEN
        FaultAlarm := FALSE;
    END_IF;

    IF Stop THEN
        Run := FALSE;
        DiverterA := FALSE;
        DiverterB := FALSE;
    ELSIF Start AND NOT Stop AND NOT FaultAlarm AND NOT SensorFault THEN
        Run := TRUE;
    END_IF;

    NewPart := FALSE;
    partEdge(CLK := PartSensor);
    IF Run AND NOT SensorFault AND NOT FaultAlarm AND partEdge.Q THEN
        NewPart := TRUE;
        (* 缺陷：分类反接——金属误入 B 类推杆/计数，非金属误入 A 类推杆/计数 *)
        IF MetalSensor THEN
            DiverterB := TRUE;
            DiverterA := FALSE;
            CountB := CountB + 1;
        ELSE
            DiverterA := TRUE;
            DiverterB := FALSE;
            CountA := CountA + 1;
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

    Conveyor := Run;
    TotalCount := CountA + CountB;
END_PROGRAM
