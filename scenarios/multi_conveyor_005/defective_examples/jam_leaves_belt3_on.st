(* 缺陷样本：堵塞时未紧急停止下游 Belt3，报警锁存期间 Belt3 仍保持运行 *)
PROGRAM Main
VAR_INPUT
    Start : BOOL;
    Stop : BOOL;
    JamSensor : BOOL;
    Reset : BOOL;
END_VAR
VAR_OUTPUT
    Belt3 : BOOL;
    Belt2 : BOOL;
    Belt1 : BOOL;
    Alarm : BOOL;
    Running : BOOL;
END_VAR
VAR
    State : INT := 0;
    OldState : INT := 0;
    tStartB2 : TON;
    tStartB1 : TON;
    tStopB2 : TON;
    tStopB3 : TON;
END_VAR
    OldState := State;

    IF JamSensor THEN
        State := 6;
    ELSIF State = 6 THEN
        IF Reset THEN
            State := 0;
        END_IF;
    ELSE
        IF (State = 0) AND Start AND NOT Stop THEN
            State := 1;
        END_IF;
        IF Stop AND ((State = 1) OR (State = 2) OR (State = 3)) THEN
            IF State = 1 THEN
                State := 5;
            ELSE
                State := 4;
            END_IF;
        END_IF;
    END_IF;

    tStartB2(IN := (State = 1), PT := T#40ms);
    tStartB1(IN := (State = 2), PT := T#40ms);
    tStopB2(IN := (State = 4), PT := T#30ms);
    tStopB3(IN := (State = 5), PT := T#30ms);

    IF State = 1 THEN
        IF tStartB2.Q THEN State := 2; END_IF;
    ELSIF State = 2 THEN
        IF tStartB1.Q THEN State := 3; END_IF;
    ELSIF State = 4 THEN
        IF tStopB2.Q THEN State := 5; END_IF;
    ELSIF State = 5 THEN
        IF tStopB3.Q THEN State := 0; END_IF;
    END_IF;

    IF (State = 2) AND (OldState = 1) THEN
        tStartB1(IN := TRUE, PT := T#40ms);
    ELSIF (State = 5) AND (OldState = 4) THEN
        tStopB3(IN := TRUE, PT := T#30ms);
    END_IF;

    (* 缺陷：报警锁存态 State=6 仍令 Belt3 保持 TRUE，未做到堵塞立即全停 *)
    Belt3 := (State = 1) OR (State = 2) OR (State = 3) OR (State = 4) OR (State = 5) OR (State = 6);
    Belt2 := (State = 2) OR (State = 3) OR (State = 4);
    Belt1 := (State = 3);
    Running := (State = 3);
    Alarm := (State = 6);
END_PROGRAM
