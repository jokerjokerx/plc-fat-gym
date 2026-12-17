(* 缺陷样本：绿灯相位 TON 预设值错误写成 T#40ms，提前切换 *)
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
    ELSIF NOT Enable THEN
        State := 0;
    ELSIF (State = 0) OR (State = 9) THEN
        State := 1;
    END_IF;

    (* 缺陷：相位 1 与相位 3 绿灯定时预设值写成 T#40ms，应为 T#60ms *)
    t1(IN := Enable AND NOT FaultMode AND (State = 1), PT := T#40ms);
    t2(IN := Enable AND NOT FaultMode AND (State = 2), PT := T#30ms);
    t3(IN := Enable AND NOT FaultMode AND (State = 3), PT := T#40ms);
    t4(IN := Enable AND NOT FaultMode AND (State = 4), PT := T#30ms);

    NextState := State;
    IF Enable AND NOT FaultMode THEN
        CASE State OF
            1: IF t1.Q THEN NextState := 2; END_IF;
            2: IF t2.Q THEN NextState := 3; END_IF;
            3: IF t3.Q THEN NextState := 4; END_IF;
            4: IF t4.Q THEN NextState := 1; END_IF;
        END_CASE;
    END_IF;
    State := NextState;

    IF State <> OldState THEN
        IF State = 1 THEN
            t1(IN := TRUE, PT := T#40ms);
        ELSIF State = 2 THEN
            t2(IN := TRUE, PT := T#30ms);
        ELSIF State = 3 THEN
            t3(IN := TRUE, PT := T#40ms);
        ELSIF State = 4 THEN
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
