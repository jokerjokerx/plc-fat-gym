(* 缺陷样本：Enable 仅在首次启动生效，运行中途禁用后未回到全红安全态 *)
PROGRAM Main
VAR_INPUT
    Enable : BOOL;
    FaultMode : BOOL;
END_VAR
VAR_OUTPUT
    NS_Green : BOOL;
    NS_Yellow : BOOL;
    NS_Red : BOOL;
    EW_Green : BOOL;
    EW_Yellow : BOOL;
    EW_Red : BOOL;
    StateCode : INT;
END_VAR
VAR
    State : INT := 0;
    OldState : INT := 0;
    NextState : INT := 0;
    t1 : TON;
    t2 : TON;
    t3 : TON;
    t4 : TON;
END_VAR
    OldState := State;

    IF FaultMode THEN
        State := 9;
    ELSIF State = 9 THEN
        IF Enable THEN
            State := 1;
        ELSE
            State := 0;
        END_IF;
    ELSIF (State = 0) AND Enable THEN
        State := 1;
    END_IF;

    (* 缺陷：定时器与相位推进未受 Enable 约束，禁用后绿灯循环继续运行 *)
    t1(IN := NOT FaultMode AND (State = 1), PT := T#60ms);
    t2(IN := NOT FaultMode AND (State = 2), PT := T#30ms);
    t3(IN := NOT FaultMode AND (State = 3), PT := T#60ms);
    t4(IN := NOT FaultMode AND (State = 4), PT := T#30ms);

    NextState := State;
    IF NOT FaultMode THEN
        CASE State OF
            1: IF t1.Q THEN NextState := 2; END_IF;
            2: IF t2.Q THEN NextState := 3; END_IF;
            3: IF t3.Q THEN NextState := 4; END_IF;
            4: IF t4.Q THEN NextState := 1; END_IF;
        END_CASE;
    END_IF;
    State := NextState;

    IF State <> OldState THEN
        IF (State = 1) AND NOT FaultMode THEN
            t1(IN := TRUE, PT := T#60ms);
        ELSIF (State = 2) AND NOT FaultMode THEN
            t2(IN := TRUE, PT := T#30ms);
        ELSIF (State = 3) AND NOT FaultMode THEN
            t3(IN := TRUE, PT := T#60ms);
        ELSIF (State = 4) AND NOT FaultMode THEN
            t4(IN := TRUE, PT := T#30ms);
        END_IF;
    END_IF;

    StateCode := State;
    NS_Green := (State = 1);
    NS_Yellow := (State = 2) OR (State = 9);
    NS_Red := (State = 0) OR (State = 3) OR (State = 4);
    EW_Green := (State = 3);
    EW_Yellow := (State = 4) OR (State = 9);
    EW_Red := (State = 0) OR (State = 1) OR (State = 2);
END_PROGRAM
