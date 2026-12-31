// A struct and an enum of our own that Swift imports from C.
typedef struct { int first; int second; } CPoint;
typedef enum __attribute__((enum_extensibility(closed))) CColor : int { CColorRed, CColorGreen, CColorBlue } CColor;
typedef struct { void *pointer; long count; } CSpan;
