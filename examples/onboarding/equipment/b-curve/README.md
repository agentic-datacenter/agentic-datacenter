# Fixture B: a performance curve, in other units

Synthetic. "Fictional Cooling Co." "FC-300" does not exist. Capacity is given in tons of
refrigeration and the rated temperatures in Fahrenheit: both are normalized, with the
original kept. The part-load COP points are kept as given; `cooling.chw_plant` uses the
rated point only, so the curve is checked against the rated point (the 100 % row must be
the rated COP within 1 %) and reported as not used, never fitted.
